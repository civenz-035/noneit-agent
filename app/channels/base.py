"""Channel Gateway abstractions and AgentLoop message bridge (Adapter Pattern)."""
import asyncio
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from app.channels.policies import ChannelPolicyStore
from app.channels.voice_notes import is_voice_note, transcribe_inbound_voice, voice_reply_audio
from app.commands.settings import resolve_thinking_level, thinking_effort
from app.config import get_settings
from app.core import AgentLoop, DEFAULT_SYSTEM_PROMPT
from app.core.event_broker import get_event_broker
from app.core.prompt_files import PromptFiles
from app.core.session_coordinator import (
    SessionBusyError,
    TurnOutcome,
    TurnState,
    get_session_coordinator,
)
from app.memory import ContextManager, SQLiteMemoryStore, SQLiteSessionStore
from app.observability import RetryPolicy, SQLiteTraceStore
from app.providers.bedrock_mantle import BedrockMantleProvider
from app.security import PendingApproval, RiskLevel, SQLiteApprovalStore, SecurityPolicy
from app.skills import SkillRegistry
from app.tools import MCPClientManager, PluginLoader, create_default_registry


class InboundMessage(BaseModel):
    """Normalized incoming message from any chat platform."""

    channel: str
    sender_id: str
    chat_id: str
    text: str
    message_id: Optional[str] = None
    sender_name: Optional[str] = None
    is_group: bool = False
    group_id: Optional[str] = None
    is_mentioned: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @property
    def session_id(self) -> str:
        return f"{self.channel}:{self.chat_id}"


class OutboundMessage(BaseModel):
    """Normalized outgoing message to send back through a ChannelAdapter."""

    chat_id: str
    text: str
    reply_to_message_id: Optional[str] = None


class ChannelAdapter(ABC):
    """Abstract adapter for external messaging channels (WhatsApp, Telegram, etc.)."""

    channel_name: str

    @abstractmethod
    def parse_webhook(self, payload: Dict[str, Any]) -> List[InboundMessage]:
        """Extract normalized InboundMessages from a channel webhook payload."""
        raise NotImplementedError

    @abstractmethod
    async def send_message(self, message: OutboundMessage) -> Dict[str, Any]:
        """Send an OutboundMessage back to the channel."""
        raise NotImplementedError

    async def fetch_voice_note(self, media_id: str) -> Optional[bytes]:
        """Download a channel-hosted voice note; ``None`` when unsupported."""
        return None

    async def send_voice_note(
        self,
        chat_id: str,
        audio: bytes,
        reply_to_message_id: Optional[str] = None,
        mime_type: str = "audio/ogg",
    ) -> Dict[str, Any]:
        """Send a spoken voice note; channels that cannot do it report an error."""
        return {"error": "voice notes are not supported on this channel", "success": False}

    def is_configured(self) -> bool:
        """Whether this channel adapter has required configuration."""
        return False

    def status(self) -> Dict[str, Any]:
        """Return non-sensitive configuration status for this channel."""
        return {"configured": self.is_configured()}


class ChannelGateway:
    """Routes InboundMessages through AgentLoop and sends replies via ChannelAdapter."""

    def __init__(
        self,
        adapter: ChannelAdapter,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        max_steps: int = 5,
    ) -> None:
        self.adapter = adapter
        self.system_prompt = system_prompt
        self.max_steps = max_steps

    async def handle_message(self, inbound: InboundMessage) -> Dict[str, Any]:
        """Process a single InboundMessage and deliver the reply via adapter."""
        text = (inbound.text or "").strip()
        session_store = SQLiteSessionStore()
        session_id = inbound.session_id

        async def _send_reply(reply_text: str) -> bool:
            """Deliver a reply through the adapter.

            Returns True only when the channel accepted the message. Every reply
            path must report this so the gateway never sends a second copy.
            """
            if not reply_text:
                return False
            delivery = await self.adapter.send_message(
                OutboundMessage(
                    chat_id=inbound.chat_id,
                    text=reply_text,
                    reply_to_message_id=inbound.message_id,
                )
            )
            return not (isinstance(delivery, dict) and delivery.get("error"))

        async def _send_voice(reply_text: str) -> bool:
            """Deliver the reply as a spoken voice note; False means fall back to text."""
            if not reply_text:
                return False
            try:
                audio_bytes, mime_type = await voice_reply_audio(reply_text)
            except Exception:
                # Synthesis or conversion failed — fall back to a text reply.
                return False
            try:
                delivery = await self.adapter.send_voice_note(
                    inbound.chat_id, audio_bytes, inbound.message_id, mime_type
                )
            except Exception:
                # Adapter or network failure must never break the webhook.
                return False
            return not (isinstance(delivery, dict) and delivery.get("error"))

        voice_note = is_voice_note(inbound)
        if voice_note:
            try:
                text = await transcribe_inbound_voice(inbound, self.adapter)
            except Exception as exc:
                reply_text = f"ฟังข้อความเสียงไม่สำเร็จ: {exc}"
                delivered = await _send_reply(reply_text)
                return {
                    "session_id": session_id,
                    "reply": reply_text,
                    "stop_reason": "voice_error",
                    "delivered": delivered,
                }
            inbound.text = text

        policy_store = ChannelPolicyStore()
        policy_store.ensure_defaults()
        decision = policy_store.evaluate(
            channel=inbound.channel,
            sender_id=inbound.sender_id,
            text=text,
            is_group=inbound.is_group,
            group_id=inbound.group_id,
            is_mentioned=inbound.is_mentioned,
        )
        if not decision.allowed:
            delivered = await _send_reply(decision.reply_text or "")
            return {
                "session_id": session_id,
                "reply": decision.reply_text or "",
                "stop_reason": "policy_denied",
                "delivered": delivered,
            }

        from app.commands import CommandRegistry

        cmd_registry = CommandRegistry()
        cmd_registry.ensure_defaults()
        parsed_cmd = CommandRegistry.parse(text)
        if parsed_cmd and parsed_cmd[0] in {
            "approve",
            "reject",
            "policy",
            "model",
            "reset",
            "thinking",
            "settings",
            "set",
        } and not decision.is_owner:
            reply_text = "Permission denied: only the owner can run this command."
            delivered = await _send_reply(reply_text)
            return {
                "session_id": session_id,
                "reply": reply_text,
                "stop_reason": "policy_denied",
                "delivered": delivered,
            }

        session_model = session_store.get_session_model(session_id)
        cmd_result = await cmd_registry.dispatch(
            text=text,
            session_id=session_id,
            channel_name=self.adapter.channel_name,
            model=session_model,
            context={"chat_id": inbound.chat_id},
        )
        if cmd_result is not None:
            if cmd_result.handled:
                reply_text = cmd_result.reply_text or ""
                delivered = await _send_reply(reply_text)
                return {
                    "session_id": session_id,
                    "reply": reply_text,
                    "stop_reason": cmd_result.stop_reason,
                    "delivered": delivered,
                }
            if cmd_result.expanded_prompt:
                text = cmd_result.expanded_prompt

        coordinator = get_session_coordinator()
        outcome: Dict[str, Any] = {}

        async def _channel_turn(turn: TurnState) -> Optional[TurnOutcome]:
            from app.api.routes.workspace_shared import (
                resolve_session_workspace_context,
            )
            from app.workspace import get_shared_ssh_pool

            memory_store = SQLiteMemoryStore()
            skill_registry = SkillRegistry()
            try:
                workspace_backend, effective_workspace_context = (
                    resolve_session_workspace_context(
                        session_id,
                        session_store=session_store,
                        pool=get_shared_ssh_pool(),
                    )
                )
            except ValueError as exc:
                return TurnOutcome(
                    "turn_error", {"detail": str(exc), "status": 400}
                )
            registry = create_default_registry(
                memory_store=memory_store,
                session_id=session_id,
                skill_registry=skill_registry,
                workspace_backend=workspace_backend,
            )
            PluginLoader().load_into(registry)
            mcp_manager = MCPClientManager()
            await mcp_manager.connect_and_register(registry)

            recalled = memory_store.search(text, limit=5) if text else []
            memory_context = SQLiteMemoryStore.format_for_context(
                recalled, max_chars=2000
            )
            skills_context = skill_registry.format_index_for_context(prompt=text)
            history = session_store.get_history(session_id)

            def _risk_lookup(tool_name: str) -> RiskLevel:
                tool = registry.get(tool_name)
                return tool.risk_level if tool is not None else RiskLevel.READ_ONLY

            effective_system_prompt = self.system_prompt
            all_tools = registry.to_openai_tools() or []
            allowed_tool_names: Optional[List[str]] = None
            if decision.read_only_only:
                allowed_tool_names = [
                    name
                    for name in registry.list_tools()
                    if _risk_lookup(name) == RiskLevel.READ_ONLY
                ]
                allowed_set = set(allowed_tool_names)
                all_tools = [
                    t
                    for t in all_tools
                    if t.get("function", {}).get("name") in allowed_set
                ]
                effective_system_prompt = (
                    f"{self.system_prompt}\n\n"
                    "[Channel Policy] Current sender is a non-owner guest. "
                    "Only read-only tools are enabled; do not reveal private files or secrets."
                )

            async def _on_event(ev) -> None:
                from app.core.shared_turn import _translate_event

                translated = _translate_event(ev)
                if translated is not None:
                    turn.emit(translated[0], translated[1])

            prompt_files = PromptFiles()

            try:
                async with BedrockMantleProvider() as provider:
                    provider.reasoning_effort = thinking_effort(
                        resolve_thinking_level(session_id)
                    )
                    agent = AgentLoop(
                        provider=provider,
                        system_prompt=effective_system_prompt,
                        prompt_files=prompt_files,
                        workspace_context=effective_workspace_context,
                        memory_context=memory_context,
                        skills_context=skills_context,
                        max_steps=self.max_steps,
                        tools=all_tools or None,
                        tool_executor=lambda call: registry.execute(
                            call, allowed_names=allowed_tool_names
                        ),
                        context_manager=ContextManager(),
                        security_policy=SecurityPolicy.from_settings(),
                        tool_risk_lookup=_risk_lookup,
                        retry_policy=RetryPolicy(),
                        trace_store=SQLiteTraceStore(),
                        session_id=session_id,
                        on_event=_on_event,
                        run_id=turn.run_id,
                        cancel_event=turn.cancel_event,
                    )
                    result = await agent.run(
                        user_input=text,
                        history=history or None,
                        model=session_model,
                    )
            finally:
                await mcp_manager.close_all()

            if result.stop_reason == "awaiting_approval":
                pending_names = ", ".join(tc.name for tc in result.pending_tool_calls)
                approval_id = f"{self.adapter.channel_name}_{uuid4().hex[:12]}"
                SQLiteApprovalStore().save(
                    PendingApproval(
                        run_id=approval_id,
                        session_id=session_id,
                        system_prompt=self.system_prompt,
                        memory_context=memory_context,
                        model=result.model,
                        max_steps=self.max_steps,
                        current_step=result.total_steps,
                        history_offset=agent.context_history_count,
                        allowed_tools=registry.list_tools(),
                        messages=result.messages,
                        pending_tool_calls=result.pending_tool_calls,
                        steps=result.steps,
                        run_guard_state=result.run_guard_state,
                    )
                )
                reply_text = f"ต้องขออนุมัติ: {pending_names}\nตอบ /approve หรือ /reject ({approval_id})"
                turn.emit(
                    "approval_required",
                    {
                        "pending_tool_calls": [
                            {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                            for tc in result.pending_tool_calls
                        ],
                        "approval_run_id": approval_id,
                    },
                )
            else:
                new_messages = result.messages[1 + agent.context_history_count :]
                session_store.append_messages(session_id, new_messages)
                reply_text = result.answer or "(no response)"

            outcome["reply_text"] = reply_text
            outcome["stop_reason"] = result.stop_reason
            if result.stop_reason == "cancelled":
                return TurnOutcome(
                    "turn_cancelled",
                    {"answer": reply_text, "stop_reason": "cancelled"},
                )
            return TurnOutcome(
                "turn_complete",
                {
                    "answer": reply_text,
                    "stop_reason": result.stop_reason,
                    "model": result.model,
                    "total_steps": result.total_steps,
                    "usage": result.usage,
                },
            )

        try:
            turn = await coordinator.start_turn(
                session_id=session_id,
                source=inbound.channel,
                runner=_channel_turn,
                model=session_model,
                client_id=inbound.sender_id,
                pre_events=[
                    (
                        "user_message",
                        {
                            "content": text,
                            "source": inbound.channel,
                            "client_id": inbound.sender_id,
                            "message_id": inbound.message_id,
                        },
                    )
                ],
            )
        except SessionBusyError:
            reply_text = "ยังมีข้อความก่อนหน้ากำลังประมวลผลอยู่ กรุณาลองใหม่อีกครั้ง"
            delivered = await _send_reply(reply_text)
            return {
                "session_id": session_id,
                "reply": reply_text,
                "stop_reason": "session_busy",
                "delivered": delivered,
            }

        try:
            await turn.task
        except asyncio.CancelledError:
            pass

        reply_text = outcome.get("reply_text") or "เกิดข้อผิดพลาดในการประมวลผลคำขอ"
        stop_reason = outcome.get("stop_reason") or "error"
        if "reply_text" not in outcome:
            broker = get_event_broker()
            last = broker.history(session_id, 0)
            for item in reversed(last):
                if item.event == "turn_error" and item.turn_id == turn.turn_id:
                    reply_text = f"เกิดข้อผิดพลาด: {item.data.get('detail', 'unknown error')}"
                    break

        delivered = False
        mode = get_settings().voice_whatsapp_reply if voice_note else "text"
        if mode in ("voice", "both"):
            delivered = await _send_voice(reply_text)
        if mode == "both" or not delivered:
            delivered = (await _send_reply(reply_text)) or delivered
        return {
            "session_id": session_id,
            "reply": reply_text,
            "stop_reason": stop_reason,
            "delivered": delivered,
        }

    async def handle_webhook(self, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Parse webhook payload and process every inbound message."""
        messages = self.adapter.parse_webhook(payload)
        outcomes: List[Dict[str, Any]] = []
        for msg in messages:
            outcomes.append(await self.handle_message(msg))
        return outcomes
