import time
from typing import Optional

import serial


def read_serial(port: str, baud: int, duration_s: float = 5.0, open_timeout_s: float = 5.0) -> str:
    """
    Read lines from a serial port for duration_s seconds.

    Tries to open the port for up to open_timeout_s seconds, to handle the MCU
    reboot / USB re-enumeration after upload.
    """
    ser = None
    t0 = time.time()

    # Try to open the port repeatedly for up to open_timeout_s
    while ser is None and (time.time() - t0) < open_timeout_s:
        try:
            ser = serial.Serial(port, baud, timeout=0.1)
        except Exception:
            time.sleep(0.2)  # wait a bit and retry

    if ser is None:
        return f"[ERROR] Failed to open {port} @ {baud} within {open_timeout_s}s."

    lines = []
    start = time.time()
    try:
        while time.time() - start < duration_s:
            line = ser.readline()
            if line:
                try:
                    text = line.decode(errors="replace").rstrip("\r\n")
                except Exception:
                    text = repr(line)
                lines.append(text)
    finally:
        ser.close()

    if not lines:
        return "[INFO] No data received."
    return "\n".join(lines)
