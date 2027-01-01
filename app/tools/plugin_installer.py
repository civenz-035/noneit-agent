"""Safe installer, template generator, and remover for Python tool plugins."""
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.config import get_settings
from app.tools.plugins import PluginLoader
from app.tools.registry import ToolRegistry

PLUGIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
MAX_PLUGIN_CODE_BYTES = 200_000

PLUGIN_TEMPLATES: Dict[str, str] = {
    "echo": '''"""Starter plugin: echo text with a prefix."""
from pydantic import BaseModel, Field

from app.tools.base import BaseTool


class EchoArgs(BaseModel):
    text: str = Field(..., description="Text to echo back.")


class EchoTool(BaseTool):
    name = "plugin_{tool_name}"
    description = "{description}"
    args_schema = EchoArgs

    async def run(self, text: str) -> str:
        return f"[{name}] {{text}}"


TOOLS = [EchoTool()]
''',
    "http_json": '''"""Starter plugin: fetch JSON from a URL."""
import json
import httpx
from pydantic import BaseModel, Field

from app.tools.base import BaseTool


class FetchJsonArgs(BaseModel):
    url: str = Field(..., description="HTTP/HTTPS URL to fetch JSON from.")


class FetchJsonTool(BaseTool):
    name = "plugin_{tool_name}"
    description = "{description}"
    args_schema = FetchJsonArgs

    async def run(self, url: str) -> str:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return json.dumps(resp.json(), ensure_ascii=False, indent=2)[:8000]


TOOLS = [FetchJsonTool()]
''',
    "blank": '''"""Custom Python tool plugin."""
from app.tools.base import BaseTool, EmptyArgs


class CustomTool(BaseTool):
    name = "plugin_{tool_name}"
    description = "{description}"
    args_schema = EmptyArgs

    async def run(self) -> str:
        return "ok from {name}"


TOOLS = [CustomTool()]
''',
}


class PluginInstallError(ValueError):
    """Raised when a plugin install or delete request is invalid."""


def normalize_plugin_name(raw_name: str) -> str:
    name = (raw_name or "").strip().lower()
    if name.endswith(".py"):
        name = name[:-3]
    if not name or not PLUGIN_NAME_RE.match(name):
        raise PluginInstallError(
            "Plugin name must match a-z, 0-9, '-' or '_' (max 48 chars)."
        )
    if name.startswith("_"):
        raise PluginInstallError("Plugin name cannot start with '_'.")
    return name


def _resolve_plugins_dir(plugins_dir: Optional[Path] = None) -> Path:
    return (
        Path(plugins_dir).resolve()
        if plugins_dir is not None
        else get_settings().plugins_dir.resolve()
    )


def _assert_inside(root: Path, target: Path) -> None:
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise PluginInstallError("Invalid plugin path.") from exc


def render_template(name: str, template: str = "echo", description: str = "") -> str:
    safe_name = normalize_plugin_name(name)
    tpl_key = (template or "echo").strip().lower()
    tpl = PLUGIN_TEMPLATES.get(tpl_key)
    if tpl is None:
        raise PluginInstallError(
            f"Unknown template '{template}'. Choose from: {', '.join(sorted(PLUGIN_TEMPLATES))}."
        )
    tool_name = safe_name.replace("-", "_")
    desc = (description or f"Custom tool plugin ({safe_name}).").strip().replace('"', "'")
    return tpl.format(name=safe_name, tool_name=tool_name, description=desc)


def list_plugins_detailed(plugins_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return both legacy PluginLoadReport fields and structured per-plugin info."""
    root = _resolve_plugins_dir(plugins_dir)
    loader = PluginLoader(plugins_dir=root)
    registry = ToolRegistry()
    files = loader.discover_files()

    plugins: List[Dict[str, Any]] = []
    loaded_plugins: List[str] = []
    registered_tools: List[str] = []
    errors: Dict[str, str] = {}

    for path in files:
        is_package = path.name == "plugin.py"
        label = path.parent.name if is_package else path.stem
        before = set(registry.list_tools())
        error_msg: Optional[str] = None
        try:
            import importlib.util
            from app.tools.base import BaseTool

            module_name = f"par_plugin_{label}_{uuid4().hex[:8]}"
            spec = importlib.util.spec_from_file_location(module_name, str(path))
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot create module spec for {path}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            register_fn = getattr(module, "register_tools", None)
            if callable(register_fn):
                register_fn(registry)
            else:
                tools_attr = getattr(module, "TOOLS", None)
                if isinstance(tools_attr, (list, tuple)):
                    for tool in tools_attr:
                        if isinstance(tool, BaseTool):
                            registry.register(tool)
                else:
                    raise ValueError(
                        "Plugin must define register_tools(registry) or TOOLS list."
                    )
            after = set(registry.list_tools())
            tools_added = sorted(after - before)
            loaded_plugins.append(label)
            registered_tools.extend(tools_added)
        except Exception as exc:
            tools_added = []
            error_msg = str(exc)
            errors[label] = error_msg

        try:
            rel_path = str(path.resolve().relative_to(root))
        except ValueError:
            rel_path = path.name

        plugins.append(
            {
                "name": label,
                "kind": "package" if is_package else "file",
                "path": rel_path,
                "tools": tools_added,
                "registered_tools": tools_added,
                "status": "error" if error_msg else "loaded",
                "error": error_msg,
                "size_bytes": path.stat().st_size if path.exists() else 0,
            }
        )

    return {
        "plugins_dir": str(root),
        "templates": sorted(PLUGIN_TEMPLATES.keys()),
        "loaded_plugins": loaded_plugins,
        "registered_tools": registered_tools,
        "errors": errors,
        "plugins": plugins,
    }


def _test_load_single_file(path: Path) -> List[str]:
    import importlib.util
    from app.tools.base import BaseTool

    temp_registry = ToolRegistry()
    module_name = f"par_plugin_verify_{uuid4().hex[:8]}"
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    register_fn = getattr(module, "register_tools", None)
    if callable(register_fn):
        register_fn(temp_registry)
    else:
        tools_attr = getattr(module, "TOOLS", None)
        if isinstance(tools_attr, (list, tuple)):
            for tool in tools_attr:
                if isinstance(tool, BaseTool):
                    temp_registry.register(tool)
        else:
            raise ValueError(
                "Plugin must define register_tools(registry) or TOOLS list."
            )
    return temp_registry.list_tools()


def install_plugin(
    *,
    name: str,
    code: Optional[str] = None,
    template: str = "echo",
    description: str = "",
    overwrite: bool = False,
    validate: bool = True,
    plugins_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Write a plugin file into plugins_dir and verify it loads cleanly."""
    safe_name = normalize_plugin_name(name)
    root = _resolve_plugins_dir(plugins_dir)
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{safe_name}.py"
    _assert_inside(root, target)

    if target.exists() and not overwrite:
        raise PluginInstallError(
            f"Plugin '{safe_name}' already exists. Enable overwrite to replace it."
        )

    source = code if (code is not None and code.strip()) else render_template(
        safe_name, template=template, description=description
    )
    encoded = source.encode("utf-8")
    if len(encoded) > MAX_PLUGIN_CODE_BYTES:
        raise PluginInstallError(
            f"Plugin file is too large (max {MAX_PLUGIN_CODE_BYTES} bytes)."
        )

    backup: Optional[bytes] = target.read_bytes() if target.exists() else None
    target.write_bytes(encoded)

    registered_tools: List[str] = []
    if validate:
        try:
            registered_tools = _test_load_single_file(target)
        except Exception as exc:
            if backup is not None:
                target.write_bytes(backup)
            else:
                target.unlink(missing_ok=True)
            raise PluginInstallError(f"Plugin failed validation: {exc}") from exc

    return {
        "ok": True,
        "name": safe_name,
        "path": target.name,
        "registered_tools": registered_tools,
        "size_bytes": len(encoded),
    }


def delete_plugin(name: str, plugins_dir: Optional[Path] = None) -> bool:
    """Delete a file plugin (<name>.py) or package plugin (<name>/) inside plugins_dir."""
    safe_name = normalize_plugin_name(name)
    root = _resolve_plugins_dir(plugins_dir)
    if not root.exists():
        return False

    file_target = root / f"{safe_name}.py"
    _assert_inside(root, file_target)
    if file_target.is_file():
        file_target.unlink()
        return True

    dir_target = root / safe_name
    _assert_inside(root, dir_target)
    if dir_target.is_dir():
        shutil.rmtree(dir_target)
        return True

    return False
