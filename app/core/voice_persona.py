"""Spoken-delivery contract for voice runs.

Voice turns use the same :class:`AgentLoop` as typed prompts; this layer only
changes *how* the answer is delivered so speech synthesis can read it aloud
without markdown noise. The base prompt (built-in default plus the operator's
SOUL.md and AGENTS.md layers) is always kept.

The layer is applied server-side from ``AgentRunRequest.voice_mode`` so the
browser never has to duplicate prompt text.
"""

VOICE_MARKER = "## โหมดเสียง (voice mode)"

VOICE_PERSONA_PROMPT = "\n".join(
    [
        VOICE_MARKER,
        "- ตอบให้พูดออกเสียงได้ทันที: สั้น กระชับ ไม่เกิน 3 ประโยค เว้นแต่ผู้ใช้ขอรายละเอียด",
        "- ขึ้นต้นด้วยคำตอบหรือข้อสรุปก่อน แล้วค่อยตามด้วยเหตุผลสั้น ๆ ถ้าจำเป็น",
        "- ห้ามใช้ markdown, ตาราง, bullet, โค้ดบล็อก, emoji, URL หรือพาธไฟล์ในคำตอบ",
        "- เขียนตัวเลข หน่วย และตัวย่อเป็นคำที่อ่านออกเสียงได้ เช่น \"หนึ่งพันสองร้อยบาท\"",
        "- ถ้าต้องใช้เครื่องมือ ให้บอกสั้น ๆ หนึ่งบรรทัดว่ากำลังทำอะไร แล้วสรุปผลด้วยประโยคสั้น",
        "- ใช้สรรพนามและน้ำเสียงตาม SOUL.md และตอบด้วยภาษาที่ผู้ใช้พูดด้วย",
        "- ปิดท้ายด้วยคำลงท้ายสุภาพแบบภาษาไทย (ครับ/ค่ะ) ตามเพศของเสียงที่ตั้งไว้ ให้ฟังเป็นธรรมชาติ",
    ]
)


def apply_voice_persona(system_prompt: str) -> str:
    """Return *system_prompt* with the spoken-delivery contract appended once."""
    base = (system_prompt or "").strip()
    if not base:
        return VOICE_PERSONA_PROMPT
    if VOICE_MARKER in base:
        return base
    return f"{base}\n\n{VOICE_PERSONA_PROMPT}"
