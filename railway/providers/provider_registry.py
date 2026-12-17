"""Provider registry, capability discovery, health aggregation, and authorized failover."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from backend.shared.config import get_settings
from railway.models.schemas import ProviderHealthSnapshot, ProviderStatus
from railway.providers.base import (
    ProviderCapability,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    RailwayProvider,
)
from railway.providers.loko import LokoProvider
from railway.providers.ntes_authorized import NTESAuthorizedProvider
from railway.providers.railcore import RailCoreProvider

T = TypeVar("T")


class ProviderRegistry:
    """Maintains all configured railway providers and resolves authorized failover targets."""

    def __init__(self, providers: list[RailwayProvider] | None = None) -> None:
        default_list: list[RailwayProvider] = [
            NTESAuthorizedProvider(),
            RailCoreProvider(),
            LokoProvider(),
        ]
        self._providers: dict[str, RailwayProvider] = {
            p.provider_id: p for p in (providers or default_list)
        }

    def list_health(self) -> list[ProviderHealthSnapshot]:
        return [p.health() for p in self._providers.values()]

    def ordered_candidates(self, capability: ProviderCapability) -> list[RailwayProvider]:
        primary = get_settings().railway_primary_provider
        capable = [p for p in self._providers.values() if p.supports(capability)]
        # Put primary configured provider first, then healthy authorized failover providers
        capable.sort(
            key=lambda p: (
                0 if p.provider_id == primary else (1 if p.is_official else 2),
                p.provider_id,
            )
        )
        return capable

    def execute_with_failover(
        self,
        capability: ProviderCapability,
        call_fn: Callable[[RailwayProvider], T],
    ) -> T:
        """
        Invoke primary authorized provider supporting `capability`. Fail over ONLY to alternate
        providers that are both authorized for backend use and healthy.
        """
        candidates = self.ordered_candidates(capability)
        if not candidates:
            raise ProviderNotSupportedError("registry", capability.value)

        errors: list[str] = []
        for prov in candidates:
            h = prov.health()
            if not h.authorized_for_backend or h.status in {
                ProviderStatus.BLOCKED_PERMISSION_REQUIRED,
                ProviderStatus.CIRCUIT_OPEN,
                ProviderStatus.CONFIGURED_NOT_ACTIVE,
                ProviderStatus.UNAVAILABLE,
            }:
                errors.append(f"{prov.provider_id}: {h.status.value} ({h.last_error or 'inactive'})")
                continue
            try:
                return call_fn(prov)
            except ProviderNotSupportedError:
                errors.append(f"{prov.provider_id}: NOT_SUPPORTED")
                continue
            except Exception as exc:
                errors.append(f"{prov.provider_id}: {exc}")
                continue

        raise ProviderUnavailableError(
            "ALL_PROVIDERS_UNAVAILABLE",
            "; ".join(errors) or "No authorized railway provider is active",
            "registry",
        )
