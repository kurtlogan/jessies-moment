# Jessie's Moment
# Copyright (C) 2026 Kurt Logan
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Live mic-to-speakers passthrough using a sounddevice full-duplex stream."""
from __future__ import annotations

import threading

try:
    import numpy as np
    import sounddevice as sd
    _HAS_SD = True
    _IMPORT_ERROR: Exception | None = None
except Exception as exc:  # ImportError, OSError if PortAudio missing, etc.
    _HAS_SD = False
    _IMPORT_ERROR = exc

from src import config


class MicMonitor:
    """Opens a low-latency duplex stream that routes mic input to the speakers.

    Runs alongside pygame's audio output — CoreAudio mixes the two streams
    automatically, so the user hears the instrumental and their own voice.
    """

    def __init__(
        self,
        samplerate: float | None = None,
        blocksize: int = config.MIC_BLOCK_SIZE,
        gain: float = config.MIC_DEFAULT_GAIN,
    ) -> None:
        self.samplerate = samplerate
        self.blocksize = blocksize
        self._gain = float(gain)
        self._stream = None
        self._lock = threading.Lock()
        self._last_error: str | None = None

    @staticmethod
    def available() -> bool:
        return _HAS_SD

    @staticmethod
    def import_error() -> str | None:
        return None if _IMPORT_ERROR is None else str(_IMPORT_ERROR)

    def is_running(self) -> bool:
        return self._stream is not None and self._stream.active

    @property
    def gain(self) -> float:
        return self._gain

    def set_gain(self, gain: float) -> None:
        # Clamp to a sane range so a stray slider can't blow out speakers.
        self._gain = max(0.0, min(float(gain), config.MIC_GAIN_MAX))

    def last_error(self) -> str | None:
        return self._last_error

    def start(self) -> None:
        if not _HAS_SD:
            raise RuntimeError(
                "sounddevice is not available: " + (str(_IMPORT_ERROR) or "unknown")
            )

        with self._lock:
            if self._stream is not None:
                return

            def callback(indata, outdata, frames, time_info, status):
                # Status flags (overflow/underflow) are non-fatal — note them
                # so the UI can surface a warning if needed.
                if status:
                    self._last_error = str(status)
                if self._gain == 1.0:
                    outdata[:] = indata
                else:
                    np.multiply(indata, self._gain, out=outdata)

            # PortAudio requires both ends of a duplex stream to agree on
            # the same sample rate. Different mics and outputs often default
            # to different rates (e.g. AirPods 24 kHz, built-in 48 kHz), so
            # we walk through a list of candidates and use the first that
            # opens cleanly. An explicit ``samplerate`` overrides the list.
            candidates: list[float] = (
                [float(self.samplerate)]
                if self.samplerate
                else [float(r) for r in config.MIC_SAMPLE_RATES]
            )

            stream = None
            last_exc: Exception | None = None
            for rate in candidates:
                try:
                    s = sd.Stream(
                        samplerate=rate,
                        blocksize=self.blocksize,
                        channels=1,
                        dtype="float32",
                        latency="low",
                        callback=callback,
                    )
                    s.start()
                except Exception as exc:
                    last_exc = exc
                    continue
                stream = s
                break

            if stream is None:
                msg = (
                    "Could not open the mic at any of the configured sample "
                    f"rates ({', '.join(str(int(r)) for r in candidates)} Hz). "
                    "Check that an input device is connected and that the "
                    "system isn't using it exclusively elsewhere."
                )
                if last_exc is not None:
                    msg += f"\nLast error: {last_exc}"
                self._last_error = msg
                raise RuntimeError(msg)

            self._stream = stream
            self._last_error = None

    def stop(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()

    def toggle(self) -> bool:
        """Flip running state. Returns the new running state."""
        if self.is_running():
            self.stop()
            return False
        self.start()
        return True
