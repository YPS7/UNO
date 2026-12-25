"""Shared/exclusive resource lease manager to prevent concurrent worker collisions."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas import LockRequest


@dataclass
class _Lease:
    exclusive_owner: str | None = None
    shared_owners: set[str] = field(default_factory=set)


class MutexManager:
    def __init__(self) -> None:
        self._leases: dict[str, _Lease] = {}

    def can_acquire(self, task_id: str, requests: list[LockRequest]) -> bool:
        for req in requests:
            lease = self._leases.get(req.key)
            if not lease:
                continue
            if req.mode == "exclusive":
                others_shared = lease.shared_owners - {task_id}
                if (lease.exclusive_owner and lease.exclusive_owner != task_id) or others_shared:
                    return False
            else:
                if lease.exclusive_owner and lease.exclusive_owner != task_id:
                    return False
        return True

    def try_acquire(self, task_id: str, requests: list[LockRequest]) -> bool:
        if not self.can_acquire(task_id, requests):
            return False
        for req in requests:
            lease = self._leases.setdefault(req.key, _Lease())
            if req.mode == "exclusive":
                lease.exclusive_owner = task_id
            else:
                lease.shared_owners.add(task_id)
        return True

    def release_all(self, task_id: str) -> None:
        empty_keys: list[str] = []
        for key, lease in self._leases.items():
            if lease.exclusive_owner == task_id:
                lease.exclusive_owner = None
            lease.shared_owners.discard(task_id)
            if lease.exclusive_owner is None and not lease.shared_owners:
                empty_keys.append(key)
        for key in empty_keys:
            self._leases.pop(key, None)

    def snapshot(self) -> dict[str, dict]:
        return {
            key: {
                "exclusive": lease.exclusive_owner,
                "shared": sorted(lease.shared_owners),
            }
            for key, lease in self._leases.items()
        }
