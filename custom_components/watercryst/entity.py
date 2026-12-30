"""Shared entity identity and availability for WATERCryst."""

from __future__ import annotations

from urllib.parse import quote

from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import WatercrystCoordinator


class WatercrystEntity(CoordinatorEntity[WatercrystCoordinator]):
    """An entity with the serial-based identity used by the original core PR."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WatercrystCoordinator,
        description: EntityDescription,
    ) -> None:
        """Initialize an entity without creating its own API client or timer."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = (
            f"{coordinator.data.device.biocat_serial}_{description.key}"
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return current device metadata, retaining the existing device ID."""
        info = self.coordinator.data.device
        connections: set[tuple[str, str]] = set()
        if info.system_mac_address:
            connections.add(
                (CONNECTION_NETWORK_MAC, format_mac(info.system_mac_address))
            )
        return DeviceInfo(
            identifiers={(DOMAIN, info.biocat_serial)},
            connections=connections,
            manufacturer="WATERCryst",
            model=info.get_model_name(),
            model_id=info.device_type_number,
            name=info.name or info.biocat_serial,
            serial_number=info.biocat_serial,
            sw_version=info.current_firmware_version,
            hw_version=info.current_hardware_version,
            configuration_url=(
                "https://app.watercryst.com/devices/"
                f"{quote(info.biocat_serial, safe='')}"
            ),
        )

    @property
    def available(self) -> bool:
        """Never present stale measurements or controls as online device data."""
        return super().available and self.coordinator.data.state.online is True
