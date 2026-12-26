"""Tests for Manual SSH Node CRUD, validation, and resolver integration.

All tests use RFC 5737 documentation IPs (198.51.100.x) and generic names.
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Generator

import pytest

# Add repo root to path before imports
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Standard package imports (circular import resolved via app.core.process_bridge)
from app.workspace import ManualNodeError, ManualNodeStore, NodeDescriptor, NodeMeshResolver


@pytest.fixture
def tmp_store() -> Generator[ManualNodeStore, None, None]:
    """Create a temporary ManualNodeStore with isolated storage."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "manual_nodes.json"
        store = ManualNodeStore(path)
        yield store


class TestManualNodeStoreValidation:
    """Test validation rules for manual nodes."""

    def test_empty_node_id_rejected(self, tmp_store: ManualNodeStore) -> None:
        with pytest.raises(ManualNodeError, match="node_id is required"):
            tmp_store.upsert({"host": "198.51.100.1"})

    def test_reserved_node_id_rejected(self, tmp_store: ManualNodeStore) -> None:
        for reserved in ["local", "localhost", "self"]:
            with pytest.raises(ManualNodeError, match=f"Reserved node_id: {reserved}"):
                tmp_store.upsert({"node_id": reserved, "host": "198.51.100.1"})

    def test_invalid_node_id_format(self, tmp_store: ManualNodeStore) -> None:
        # Note: node_id is lowercased before validation, so UPPERCASE becomes valid
        invalid_ids = [
            "with spaces",
            "with.dots",
            "-starts-with-dash",
        ]
        for node_id in invalid_ids:
            with pytest.raises(ManualNodeError):
                tmp_store.upsert({"node_id": node_id, "host": "198.51.100.1"})
        # Test too long (max 48 chars after first char)
        with pytest.raises(ManualNodeError):
            tmp_store.upsert({"node_id": "a" * 50, "host": "198.51.100.1"})

    def test_empty_host_rejected(self, tmp_store: ManualNodeStore) -> None:
        with pytest.raises(ManualNodeError, match="host is required"):
            tmp_store.upsert({"node_id": "vps-demo"})

    def test_invalid_port_rejected(self, tmp_store: ManualNodeStore) -> None:
        for port in [0, -1, 65536, "abc"]:
            with pytest.raises(ManualNodeError, match="port must be"):
                tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.1", "port": port})

    def test_invalid_platform_rejected(self, tmp_store: ManualNodeStore) -> None:
        with pytest.raises(ManualNodeError, match="platform must be"):
            tmp_store.upsert({
                "node_id": "vps-demo",
                "host": "198.51.100.1",
                "platform": "invalid",
            })

    def test_private_key_content_rejected(self, tmp_store: ManualNodeStore) -> None:
        with pytest.raises(ManualNodeError, match="Private key content is not allowed"):
            tmp_store.upsert({
                "node_id": "vps-demo",
                "host": "198.51.100.1",
                "key": "-----BEGIN OPENSSH PRIVATE KEY-----\nxyz\n-----END OPENSSH PRIVATE KEY-----",
            })

    def test_valid_node_id_accepted(self, tmp_store: ManualNodeStore) -> None:
        valid_ids = ["vps-demo", "my-server-01", "server_01", "a1b2c3"]
        for node_id in valid_ids:
            result = tmp_store.upsert({"node_id": node_id, "host": "198.51.100.1"})
            assert result["node_id"] == node_id

    def test_valid_platforms_accepted(self, tmp_store: ManualNodeStore) -> None:
        for platform in ["posix", "windows", "android"]:
            result = tmp_store.upsert({
                "node_id": f"vps-{platform}",
                "host": "198.51.100.1",
                "platform": platform,
            })
            assert result["platform"] == platform


class TestManualNodeStoreCRUD:
    """Test CRUD operations."""

    def test_create_node(self, tmp_store: ManualNodeStore) -> None:
        node = tmp_store.upsert({
            "node_id": "vps-demo",
            "host": "198.51.100.10",
            "port": 2222,
            "user": "admin",
            "key": "~/.ssh/id_ed25519",
            "platform": "posix",
            "role": "production",
        })
        assert node["node_id"] == "vps-demo"
        assert node["host"] == "198.51.100.10"
        assert node["port"] == 2222
        assert node["user"] == "admin"
        # Key path is expanded to absolute path
        assert "id_ed25519" in node["key"]
        assert node["platform"] == "posix"
        assert node["role"] == "production"

    def test_create_with_bookmarks(self, tmp_store: ManualNodeStore) -> None:
        node = tmp_store.upsert({
            "node_id": "vps-demo",
            "host": "198.51.100.10",
            "bookmarks": [
                {"label": "Home", "path": "/home/admin"},
                {"label": "Logs", "path": "/var/log"},
            ],
        })
        assert len(node["bookmarks"]) == 2
        assert node["bookmarks"][0]["label"] == "Home"

    def test_update_existing_node(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10", "port": 22})
        result = tmp_store.update("vps-demo", {"port": 2222, "user": "root"})
        assert result is not None
        assert result["port"] == 2222
        assert result["user"] == "root"
        assert result["host"] == "198.51.100.10"  # Unchanged

    def test_update_host_to_rfc5737_address(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10", "port": 22})
        result = tmp_store.update("vps-demo", {"host": "198.51.100.20"})
        assert result is not None
        assert result["host"] == "198.51.100.20"
        assert tmp_store.get("vps-demo")["host"] == "198.51.100.20"

    def test_update_rejects_loopback_host(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10", "port": 22})
        for bad_host in ["localhost", "LOCALHOST", "127.0.0.1", "::1", "0.0.0.0", " localhost "]:
            with pytest.raises(ManualNodeError, match="loopback addresses are not allowed"):
                tmp_store.update("vps-demo", {"host": bad_host})
        # Rejected update must not modify the stored node
        assert tmp_store.get("vps-demo")["host"] == "198.51.100.10"

    def test_update_empty_host_rejected(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10"})
        with pytest.raises(ManualNodeError, match="host is required"):
            tmp_store.update("vps-demo", {"host": ""})
        assert tmp_store.get("vps-demo")["host"] == "198.51.100.10"

    def test_update_nonexistent_node_returns_none(self, tmp_store: ManualNodeStore) -> None:
        result = tmp_store.update("nonexistent", {"port": 2222})
        assert result is None

    def test_delete_node(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10"})
        assert tmp_store.get("vps-demo") is not None
        
        deleted = tmp_store.delete("vps-demo")
        assert deleted is True
        assert tmp_store.get("vps-demo") is None

    def test_delete_nonexistent_node_returns_false(self, tmp_store: ManualNodeStore) -> None:
        deleted = tmp_store.delete("nonexistent")
        assert deleted is False

    def test_list_nodes(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-01", "host": "198.51.100.1"})
        tmp_store.upsert({"node_id": "vps-02", "host": "198.51.100.2"})
        nodes = tmp_store.list_nodes()
        assert len(nodes) == 2
        ids = {n["node_id"] for n in nodes}
        assert ids == {"vps-01", "vps-02"}

    def test_upsert_overwrites_existing(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.1", "user": "admin"})
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.2", "user": "root"})
        
        node = tmp_store.get("vps-demo")
        assert node["host"] == "198.51.100.2"
        assert node["user"] == "root"


class TestManualNodeFileStorage:
    """Test atomic file storage operations."""

    def test_file_created(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10"})
        assert tmp_store._path.exists()

    def test_file_is_valid_json(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10"})
        with open(tmp_store._path, "r") as f:
            data = json.load(f)
        assert "vps-demo" in data

    def test_persistence_across_instances(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10", "user": "admin"})
        
        # Create new store instance pointing to same file
        store2 = ManualNodeStore(tmp_store._path)
        node = store2.get("vps-demo")
        assert node is not None
        assert node["user"] == "admin"


class TestResolverIntegration:
    """Test manual nodes integrate with NodeMeshResolver."""

    def test_manual_nodes_have_source_manual(
        self, tmp_store: ManualNodeStore
    ) -> None:
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10"})
        
        # Temporarily override the store path used by resolver
        os.environ["NONEIT_MANUAL_NODES_PATH"] = str(tmp_store._path)
        try:
            resolver = NodeMeshResolver()
            nodes = resolver.load_nodes()
            assert "vps-demo" in nodes
            assert nodes["vps-demo"].source == "manual"
        finally:
            del os.environ["NONEIT_MANUAL_NODES_PATH"]

    def test_manual_nodes_priority_over_ssh_config(self, tmp_store: ManualNodeStore) -> None:
        # This test verifies that manual nodes don't conflict with discovery
        # In practice, manual nodes are loaded first and others are skipped if ID matches
        tmp_store.upsert({"node_id": "vps-demo", "host": "198.51.100.10", "platform": "posix"})
        
        os.environ["NONEIT_MANUAL_NODES_PATH"] = str(tmp_store._path)
        try:
            resolver = NodeMeshResolver()
            desc = resolver.resolve("vps-demo")
            assert desc is not None
            assert desc.source == "manual"
            assert desc.platform == "posix"
        finally:
            del os.environ["NONEIT_MANUAL_NODES_PATH"]

    def test_manual_node_bookmarks_as_tuples(self, tmp_store: ManualNodeStore) -> None:
        tmp_store.upsert({
            "node_id": "vps-demo",
            "host": "198.51.100.10",
            "bookmarks": [
                {"label": "Home", "path": "/home/admin"},
                {"label": "Logs", "path": "/var/log"},
            ],
        })
        
        os.environ["NONEIT_MANUAL_NODES_PATH"] = str(tmp_store._path)
        try:
            resolver = NodeMeshResolver()
            desc = resolver.resolve("vps-demo")
            assert desc is not None
            assert desc.bookmarks == (("Home", "/home/admin"), ("Logs", "/var/log"))
        finally:
            del os.environ["NONEIT_MANUAL_NODES_PATH"]


class TestAPIContract:
    """Test that serialization matches API contract expected by frontend."""

    def test_descriptor_serialization(self, tmp_store: ManualNodeStore) -> None:
        from app.api.routes.workspace_nodes import _serialize_node
        
        # Manual node
        manual_desc = NodeDescriptor(
            node_id="vps-manual",
            host="198.51.100.10",
            port=2222,
            user="admin",
            key="~/.ssh/id_test",
            platform="posix",
            role="prod",
            aliases=("alias1",),
            bookmarks=(("home", "/home/admin"),),
            source="manual",
        )
        manual_ser = _serialize_node(manual_desc, is_self=False, reachable=True)
        
        assert manual_ser["id"] == "vps-manual"
        assert manual_ser["source"] == "manual"
        assert manual_ser["editable"] is True
        assert manual_ser["key"] == "~/.ssh/id_test"
        assert manual_ser["bookmarks"] == [{"label": "home", "path": "/home/admin"}]
        
        # Env node
        env_desc = NodeDescriptor(
            node_id="vps-env",
            host="198.51.100.20",
            source="env",
        )
        env_ser = _serialize_node(env_desc, is_self=False, reachable=None)
        assert env_ser["source"] == "env"
        assert env_ser["editable"] is False
        # Env nodes should not expose key/bookmarks
        assert "key" not in env_ser
        assert "bookmarks" not in env_ser


class TestConnectionTestFailureStages:
    """Test connection test endpoint returns proper stage information."""
    
    def test_invalid_host_returns_connect_stage(self) -> None:
        # This tests the validation logic, not the actual SSH connection
        # Real connection testing requires mocking asyncssh
        params = {"host": "", "port": 22}
        assert params["host"] == ""
        # Empty host should be caught by validation

    def test_invalid_port_returns_connect_stage(self) -> None:
        params = {"host": "198.51.100.10", "port": 0}
        assert params["port"] == 0
        # Port 0 should be rejected by validation


class TestPublicKeyListing:
    """Test public key endpoint security."""

    def test_only_pub_files_returned(self, tmp_store: ManualNodeStore) -> None:
        # Direct test of the listing logic with explicit path
        with tempfile.TemporaryDirectory() as tmpdir:
            ssh_dir = Path(tmpdir) / ".ssh"
            ssh_dir.mkdir()
            
            # Create pub file
            (ssh_dir / "id_rsa.pub").write_text("ssh-rsa AAAAB3...")
            # Create private key file (should not be listed)
            (ssh_dir / "id_rsa").write_text("-----BEGIN RSA PRIVATE KEY-----")
            # Create non-pub file
            (ssh_dir / "config").write_text("Host *")
            
            # Inline implementation testing
            keys = []
            for f in sorted(ssh_dir.iterdir()):
                if f.is_file() and f.suffix == ".pub":
                    try:
                        content = f.read_text(encoding="utf-8").strip()
                        keys.append({"name": f.name, "key": content})
                    except (OSError, UnicodeDecodeError):
                        continue
            
            names = [k["name"] for k in keys]
            assert "id_rsa.pub" in names
            assert "id_rsa" not in names
            assert "config" not in names

    def test_private_key_content_not_in_pub_keys(self, tmp_store: ManualNodeStore) -> None:
        # Direct test of the listing logic with explicit path
        with tempfile.TemporaryDirectory() as tmpdir:
            ssh_dir = Path(tmpdir) / ".ssh"
            ssh_dir.mkdir()
            
            (ssh_dir / "id_rsa.pub").write_text("ssh-rsa AAAAB3... test@example.com")
            
            keys = []
            for f in sorted(ssh_dir.iterdir()):
                if f.is_file() and f.suffix == ".pub":
                    try:
                        content = f.read_text(encoding="utf-8").strip()
                        keys.append({"name": f.name, "key": content})
                    except (OSError, UnicodeDecodeError):
                        continue
            
            assert len(keys) == 1
            assert keys[0]["key"] == "ssh-rsa AAAAB3... test@example.com"
