"""Manual SSH/self-hosted node storage (atomic JSON file operations).

Supports CRUD operations for manually-configured nodes via API.
Stores data in data/nodes/manual_nodes.json (overridable via env).
"""
import json
import os
import re
import stat
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

# fcntl is Unix-only; handle Windows gracefully
try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore

_DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "nodes" / "manual_nodes.json"

# Reserved node_id terms that cannot be used
_RESERVED_IDS = frozenset({"local", "localhost", "self"})

# Valid node_id pattern: lowercase alphanumeric, hyphen, underscore
_NODE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


class ManualNodeError(Exception):
    """Error for manual node operations."""
    pass


class ManualNodeStore:
    """Thread-safe atomic storage for manual nodes in JSON file."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path or Path(os.getenv("NONEIT_MANUAL_NODES_PATH", _DEFAULT_PATH))
        self._lock = threading.RLock()
        self._ensure_dir()

    def _ensure_dir(self) -> None:
        """Ensure parent directory exists with secure permissions."""
        parent = self._path.parent
        if not parent.exists():
            parent.mkdir(parents=True, exist_ok=True)
            # Best-effort secure permissions on POSIX
            try:
                os.chmod(parent, 0o700)
            except (OSError, NotImplementedError):
                pass

    def _set_secure_permissions(self, path: Path) -> None:
        """Set file permissions to 0o600 on POSIX (best-effort on Windows)."""
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        except (OSError, NotImplementedError):
            pass

    def _load(self) -> Dict[str, Dict[str, Any]]:
        """Load nodes from JSON file. Returns empty dict if file doesn't exist."""
        if not self._path.exists():
            return {}
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
                return {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _save(self, data: Dict[str, Dict[str, Any]]) -> None:
        """Atomically save nodes to JSON file using temp file + replace."""
        tmp_path = self._path.with_suffix(".tmp")
        self._ensure_dir()
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        self._set_secure_permissions(tmp_path)
        os.replace(tmp_path, self._path)

    def list_nodes(self) -> List[Dict[str, Any]]:
        """Return list of all manual nodes."""
        with self._lock:
            data = self._load()
        nodes = []
        for node_id, fields in data.items():
            node = {"node_id": node_id, **fields}
            nodes.append(node)
        return nodes

    def get(self, node_id: str) -> Optional[Dict[str, Any]]:
        """Get single node by ID. Returns None if not found."""
        with self._lock:
            data = self._load()
        if node_id not in data:
            return None
        return {"node_id": node_id, **data[node_id]}

    def upsert(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create or update a manual node. Raises ManualNodeError on validation failure."""
        node_id = node.get("node_id", "").strip().lower()
        
        # Validate node_id
        if not node_id:
            raise ManualNodeError("node_id is required")
        if node_id in _RESERVED_IDS:
            raise ManualNodeError(f"Reserved node_id: {node_id}")
        if not _NODE_ID_RE.match(node_id):
            raise ManualNodeError(
                "node_id must start with lowercase alphanumeric and contain only "
                "lowercase alphanumeric, hyphen, or underscore (max 48 chars)"
            )
        
        # Validate host
        host = node.get("host", "").strip()
        if not host:
            raise ManualNodeError("host is required")
        if host.lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            raise ManualNodeError("host must be a remote address; loopback addresses are not allowed")
        
        # Validate port
        port_raw = node.get("port", 22)
        try:
            port = int(port_raw) if port_raw is not None else 22
            if not (1 <= port <= 65535):
                raise ValueError()
        except (ValueError, TypeError):
            raise ManualNodeError("port must be an integer between 1 and 65535")
        
        # Validate platform if provided
        platform = node.get("platform")
        if platform is not None:
            platform = str(platform).strip().lower()
            if platform not in ("posix", "windows", "android"):
                raise ManualNodeError("platform must be one of: posix, windows, android")
        
        # Validate key path if provided (reject plaintext keys, only file paths)
        key = node.get("key", "").strip() if node.get("key") else ""
        if key:
            # Reject obvious private key content (armored keys have specific headers)
            key_lower = key.lower()
            if "-----BEGIN" in key or "-----END" in key:
                raise ManualNodeError(
                    "Private key content is not allowed. Only provide a file path."
                )
            # Ensure path is reasonable
            if "\n" in key or "\r" in key:
                raise ManualNodeError("Key path cannot contain newlines")
        
        # Build normalized node
        normalized: Dict[str, Any] = {
            "host": host,
            "port": port,
        }
        
        user = node.get("user", "").strip() if node.get("user") else ""
        if user:
            normalized["user"] = user
        
        if key:
            expanded_key = os.path.expandvars(os.path.expanduser(key))
            normalized["key"] = expanded_key
        
        if platform:
            normalized["platform"] = platform
        
        role = node.get("role", "").strip() if node.get("role") else ""
        if role:
            normalized["role"] = role
        
        # Process bookmarks
        bookmarks = node.get("bookmarks")
        if bookmarks is not None:
            bm_list = []
            for bm in bookmarks:
                if isinstance(bm, dict):
                    label = str(bm.get("label", "")).strip()
                    path_val = str(bm.get("path", "")).strip()
                    if label and path_val:
                        bm_list.append({"label": label, "path": path_val})
            if bm_list:
                normalized["bookmarks"] = bm_list
        
        with self._lock:
            data = self._load()
            data[node_id] = normalized
            self._save(data)
        
        return {"node_id": node_id, **normalized}

    def update(self, node_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Update existing node fields. Returns None if node not found."""
        node_id = node_id.strip().lower()
        
        with self._lock:
            data = self._load()
            if node_id not in data:
                return None
            
            existing = data[node_id].copy()
            
            # Apply updates
            if "host" in updates:
                host = updates["host"].strip() if updates["host"] else ""
                if not host:
                    raise ManualNodeError("host cannot be empty")
                if host.lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
                    raise ManualNodeError(
                        "host must be a remote address; loopback addresses are not allowed"
                    )
                existing["host"] = host
            
            if "port" in updates:
                try:
                    port = int(updates["port"]) if updates["port"] is not None else 22
                    if not (1 <= port <= 65535):
                        raise ValueError()
                    existing["port"] = port
                except (ValueError, TypeError):
                    raise ManualNodeError("port must be an integer between 1 and 65535")
            
            if "user" in updates:
                user = updates["user"].strip() if updates["user"] else ""
                if user:
                    existing["user"] = user
                elif "user" in existing:
                    del existing["user"]
            
            if "key" in updates:
                key = updates["key"].strip() if updates["key"] else ""
                if key:
                    if "-----BEGIN" in key or "-----END" in key:
                        raise ManualNodeError(
                            "Private key content is not allowed. Only provide a file path."
                        )
                    existing["key"] = os.path.expandvars(os.path.expanduser(key))
                elif "key" in existing:
                    del existing["key"]
            
            if "platform" in updates:
                platform = str(updates["platform"]).strip().lower() if updates["platform"] else ""
                if platform:
                    if platform not in ("posix", "windows", "android"):
                        raise ManualNodeError("platform must be one of: posix, windows, android")
                    existing["platform"] = platform
                elif "platform" in existing:
                    del existing["platform"]
            
            if "role" in updates:
                role = updates["role"].strip() if updates["role"] else ""
                if role:
                    existing["role"] = role
                elif "role" in existing:
                    del existing["role"]
            
            if "bookmarks" in updates:
                bookmarks = updates["bookmarks"]
                if bookmarks is not None:
                    bm_list = []
                    for bm in bookmarks:
                        if isinstance(bm, dict):
                            label = str(bm.get("label", "")).strip()
                            path_val = str(bm.get("path", "")).strip()
                            if label and path_val:
                                bm_list.append({"label": label, "path": path_val})
                    if bm_list:
                        existing["bookmarks"] = bm_list
                    elif "bookmarks" in existing:
                        del existing["bookmarks"]
                elif "bookmarks" in existing:
                    del existing["bookmarks"]
            
            data[node_id] = existing
            self._save(data)
            
            return {"node_id": node_id, **existing}

    def delete(self, node_id: str) -> bool:
        """Delete a manual node. Returns True if deleted, False if not found."""
        node_id = node_id.strip().lower()
        
        with self._lock:
            data = self._load()
            if node_id not in data:
                return False
            del data[node_id]
            self._save(data)
            return True

    def to_node_descriptors(self) -> List[Dict[str, Any]]:
        """Convert all manual nodes to descriptor-like dicts with source='manual'."""
        nodes = self.list_nodes()
        for node in nodes:
            node["source"] = "manual"
        return nodes


def get_default_manual_store() -> ManualNodeStore:
    """Return the default ManualNodeStore instance."""
    return ManualNodeStore()


__all__ = [
    "ManualNodeError",
    "ManualNodeStore",
    "get_default_manual_store",
]
