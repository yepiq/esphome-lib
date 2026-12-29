"""Native ESPHome camera client. Requires aioesphomeapi with action responses."""

import argparse
import asyncio
import json
from pathlib import Path
import re

from aioesphomeapi import APIClient
from aioesphomeapi.model import CameraState


def capture_info(jpeg: bytes) -> tuple[int, int]:
    """Return the frame's device uptime in ms and its large-still job (0 for normal)."""
    if not jpeg.startswith(b"\xff\xd8\xff\xfe") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("Missing camera comment or incomplete JPEG")
    comment = jpeg[6:4 + int.from_bytes(jpeg[4:6], "big")]
    match = re.fullmatch(rb"capture_ms=(\d+) job=(\d+)", comment)
    if not match:
        raise ValueError("Unknown camera metadata")
    return int(match[1]), int(match[2])


class Camera:
    """One client for sequential operations. Use a single owner for calibration and bursts."""

    def __init__(self, host: str):
        self.api = APIClient(host, 6053)
        self.states = {}
        self.images = asyncio.Queue(maxsize=1)

    async def __aenter__(self):
        await self.api.connect(login=True)
        try:
            entities, services = await self.api.list_entities_services()
            self.keys = {e.name: e.key for e in entities}
            self.names = {e.key: e.name for e in entities}
            self.services = {s.name: s for s in services}
            self.api.subscribe_states(self._state)
            return self
        except BaseException:
            await self.api.disconnect()
            raise

    async def __aexit__(self, *exc):
        await self.api.disconnect()

    def _state(self, state):
        if isinstance(state, CameraState):
            if self.images.full():
                self.images.get_nowait()
            self.images.put_nowait(state.data)
        elif state.key in self.names and hasattr(state, "state"):
            self.states[self.names[state.key]] = state.state

    async def _call(self, name, **args):
        reply = await self.api.execute_service(self.services[name], args, return_response=True)
        if not reply or not reply.success:
            raise RuntimeError(reply.error_message if reply else "No action response")
        data = json.loads(reply.response_data)
        if "error" in data:
            raise RuntimeError(data["error"])
        return data

    async def set(self, name: str, value: bool | int):
        """Pass bool for an auto switch or an integer for a manual register."""
        if isinstance(value, bool):
            self.api.switch_command(self.keys[name], value)
        else:
            self.api.number_command(self.keys[name], value)
        async with asyncio.timeout(12):
            while self.states.get(name) != value:
                await asyncio.sleep(0.05)

    async def brightness(self, duration_ms: int) -> list[tuple[int, float]]:
        """Read pages by offset so transport jitter cannot shift or drop samples."""
        job = (await self._call("measure_brightness", duration_ms=duration_ms))["job"]
        samples = []
        async with asyncio.timeout(duration_ms / 1000 + 12):
            while True:
                page = await self._call("brightness_result", job=job, offset=len(samples))
                samples.extend((ms, y) for ms, y in page["samples"])
                if page["done"] and len(samples) == page["count"]:
                    return samples
                if len(samples) == page["count"]:
                    await asyncio.sleep(0.25)

    async def wait_settled(self, timeout: float = 30) -> None:
        """Wait for resumed Auto controls to stabilize. Skip for an immediate still or freeze."""
        async with asyncio.timeout(timeout):
            while not self.states.get("Settled", False):
                await asyncio.sleep(0.1)

    async def still(self, large: bool = False) -> tuple[int, bytes]:
        if not self.images.empty():
            self.images.get_nowait()
        if large:
            job = (await self._call("large_still"))["job"]
        else:
            job = 0
            self.api.request_single_image()
        async with asyncio.timeout(12):
            while True:
                jpeg = await self.images.get()
                ms, picture_job = capture_info(jpeg)
                if job == picture_job:
                    return ms, jpeg


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--brightness", type=int, metavar="MS")
    mode.add_argument("--still", type=Path, metavar="FILE")
    mode.add_argument("--large", type=Path, metavar="FILE")
    args = parser.parse_args()
    async with Camera(args.host) as camera:
        if args.brightness is not None:
            print(json.dumps(await camera.brightness(args.brightness)))
        else:
            ms, jpeg = await camera.still(large=args.large is not None)
            (args.large or args.still).write_bytes(jpeg)
            print(json.dumps({"capture_ms": ms, "bytes": len(jpeg)}))


if __name__ == "__main__":
    asyncio.run(main())
