"""User settings (keybinds, timings, game mechanics), persisted to settings.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

from automation import ABORT_VK, KeySettings, PlaybackConfig, is_valid_key, normalize_key


@dataclass
class Settings:
    skill: str = "Unskilled"          # the app always starts on Unskilled (not restored from file)
    window_keywords: list[str] = field(default_factory=lambda: [
        "Gothic 1 Remake", "Gothic Remake", "GothicRemake", "Gothic"])

    # Game keys (Gothic 1 Remake defaults): W/S move the selection up/down between gates
    # (Gate 1 is the bottom plate), A/D slide the selected gate, R resets the lock and puts
    # the selection back on Gate 1.
    key_up: str = "w"
    key_down: str = "s"
    key_left: str = "a"
    key_right: str = "d"
    key_reset: str = "r"
    use_reset: bool = True
    abort_key: str = "esc"

    # Mechanics
    selection_starts_at: str = "first"   # selection when NOT resetting: "first" (Gate 1) or "last"
    invert_slide: bool = True            # pin position moves opposite to the slide key
    boundary: str = "block"              # "block" (game) or "wrap"

    # UI
    view_mode: str = "gates"             # solution view: "gates" or "keys"
    settings_version: int = 3

    # Timings (ms / s)
    focus_delay_ms: int = 300
    key_hold_ms: int = 40
    between_keys_ms: int = 10
    reset_delay_ms: int = 1000
    countdown_s: int = 5

    def key_settings(self) -> KeySettings:
        return KeySettings(self.key_up, self.key_down, self.key_left, self.key_right,
                           self.key_reset, self.use_reset, self.invert_slide)

    def playback_config(self) -> PlaybackConfig:
        return PlaybackConfig(
            focus_delay_ms=self.focus_delay_ms, key_hold_ms=self.key_hold_ms,
            between_keys_ms=self.between_keys_ms, reset_key=self.key_reset,
            use_reset=self.use_reset, reset_delay_ms=self.reset_delay_ms,
            abort_key=self.abort_key, countdown_s=self.countdown_s)

    def start_selection(self, gates: int) -> int:
        """0-based gate the selection is on when the key plan starts. Reset puts it on Gate 1."""
        if self.use_reset or self.selection_starts_at == "first":
            return 0
        return gates - 1

    def validate(self) -> list[str]:
        errors = []
        binds = {"Up": self.key_up, "Down": self.key_down,
                 "Left": self.key_left, "Right": self.key_right}
        if self.use_reset:
            binds["Reset"] = self.key_reset
        for label, key in binds.items():
            if not is_valid_key(key):
                errors.append(f"{label}: unknown key '{key}'.")
        used = [normalize_key(k) for k in binds.values()]
        if len(set(used)) != len(used):
            errors.append("Each action needs a different key.")
        abort = normalize_key(self.abort_key)
        if abort not in ABORT_VK:
            errors.append(f"Abort key must be one of: {', '.join(ABORT_VK)}.")
        elif abort in used:
            errors.append("The abort key must not be one of the playback keys.")
        for name in ("focus_delay_ms", "key_hold_ms", "between_keys_ms", "reset_delay_ms", "countdown_s"):
            if getattr(self, name) < 0:
                errors.append(f"{name} must be >= 0.")
        if self.key_hold_ms < 10:
            errors.append("Key hold below 10 ms is often dropped by UE5.")
        if not [k for k in self.window_keywords if k.strip()]:
            errors.append("Enter at least one window title keyword.")
        return errors


def load_settings(path: str) -> Settings:
    s = Settings()
    if not os.path.exists(path):
        return s
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return s
    if not isinstance(data, dict):
        return s
    if data.get("settings_version", 1) < 2:
        # v1 guessed "cursor starts on the last gate" and used other key names: start fresh there.
        data.pop("selection_starts_at", None)
    if data.get("settings_version", 1) < 3:
        if data.get("between_keys_ms") == 150:      # the old default; a custom delay is kept
            data.pop("between_keys_ms")
        data["settings_version"] = 3
    if data.get("view_mode") not in ("gates", "keys"):
        data.pop("view_mode", None)
    for fl in fields(Settings):
        if fl.name in data:
            default = getattr(s, fl.name)
            value = data[fl.name]
            if isinstance(default, bool):
                value = bool(value)
            elif isinstance(default, int):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    continue
            elif isinstance(default, list):
                if not isinstance(value, list):
                    continue
                value = [str(v) for v in value]
            else:
                value = str(value)
            setattr(s, fl.name, value)
    if s.validate():
        s = Settings()
    s.skill = Settings().skill      # always start on Unskilled; switch in the top bar when needed
    return s


def save_settings(path: str, s: Settings) -> None:
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(s), f, indent=2)
    except OSError:
        pass
