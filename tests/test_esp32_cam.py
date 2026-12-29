"""GC2145 register, brightness and native API protocol checks."""

import asyncio
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, call

from examples.esp32_cam import Camera, capture_info


class CameraTest(unittest.IsolatedAsyncioTestCase):
    def test_registers_and_luma(self):
        source = Path(__file__).with_name("gc2145_camera_host_test.cpp")
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "camera"
            subprocess.run(
                [os.environ.get("CXX", "c++"), "-std=c++17", str(source), "-o", str(binary)],
                check=True,
            )
            subprocess.run([binary], check=True)

    def test_frame_metadata(self):
        tag = b"capture_ms=4294967305 job=27"
        frame = b"\xff\xd8\xff\xfe" + (len(tag) + 2).to_bytes(2, "big") + tag + b"\xff\xd9"
        self.assertEqual(capture_info(frame), (4294967305, 27))
        for bad in (frame[:-1], frame[4:], frame.replace(b"job", b"bad")):
            with self.assertRaises(ValueError):
                capture_info(bad)

    async def test_result_pages(self):
        camera = Camera("localhost")
        samples = [(1000 + i * 35, 12.5) for i in range(70)]
        camera._call = AsyncMock(side_effect=[
            {"job": 12},
            {"count": 35, "done": False, "samples": samples[:32]},
            {"count": 70, "done": True, "samples": samples[32:64]},
            {"count": 70, "done": True, "samples": samples[64:]},
        ])
        self.assertEqual(await camera.brightness(2450), samples)
        self.assertEqual(camera._call.await_args_list, [
            call("measure_brightness", duration_ms=2450),
            *(call("brightness_result", job=12, offset=n) for n in (0, 32, 64)),
        ])

    async def test_wait_for_settled(self):
        camera = Camera("localhost")
        with self.assertRaises(TimeoutError):
            await camera.wait_settled(timeout=0)
        camera.states["Settled"] = False
        waiting = asyncio.create_task(camera.wait_settled(timeout=1))
        await asyncio.sleep(0)
        self.assertFalse(waiting.done())
        camera.states["Settled"] = True
        await waiting
