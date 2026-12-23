"""Exercise delayed and lost HTTP replies against an independent mock gateway."""
import asyncio
import json
import multiprocessing
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from agentgymnasium.core.schemas.embodiment import EmbodimentAction, EnvironmentMode
from agentgymnasium.embodiments.ros2_gateway import ROS2GatewayAdapter
from agentgymnasium.embodiments.safety import SafetySupervisor, UnknownAction


def serve_gateway(channel, received, stopped, fault):
    state = {"id": None, "sequence": 0, "x": 0.0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, data):
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/v1/observation":
                self.reply({
                    "device_id": "bench", "timestamp": time.time(), "sequence": state["sequence"],
                    "pose": {"x": state["x"], "y": 0},
                    "safety_state": "emergency_stopped" if stopped.is_set() else "disarmed",
                })
            elif self.path == f"/v1/actions/{state['id']}":
                self.reply({"action_id": state["id"], "status": "completed"})
            else:
                self.send_error(404)

        def do_POST(self):
            if self.path == "/v1/emergency-stop":
                stopped.set()
                self.reply({})
            elif self.path == "/v1/actions":
                action = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                state.update(id=action["action_id"], x=action["target_x"], sequence=state["sequence"]+1)
                received.set()
                if fault == "delay":
                    stopped.wait(5)
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
            else:
                self.send_error(404)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        channel.send(server.server_port)
        channel.close()
        server.serve_forever()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["drop", "delay"])
async def test_gateway_reconciles_disconnected_command(fault):
    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    received, stopped = ctx.Event(), ctx.Event()
    process = ctx.Process(target=serve_gateway, args=(writer, received, stopped, fault))
    process.start()
    writer.close()
    try:
        assert await asyncio.to_thread(reader.poll, 60)  # process start is slow on a busy machine
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            adapter = ROS2GatewayAdapter(device_id="bench", label="Bench", base_url=f"http://127.0.0.1:{reader.recv()}",
                                         client=client, mode=EnvironmentMode.hardware_in_the_loop, control_token="mock")
            host = SafetySupervisor(adapter)
            token = await host.arm()
            command = EmbodimentAction(kind="drive_to", target_x=.25, target_y=0)
            task = asyncio.create_task(host.execute(command, token))
            if fault == "delay":
                assert await asyncio.to_thread(received.wait, 2)
                await host.emergency_stop()
            with pytest.raises(UnknownAction) as lost:
                await asyncio.wait_for(task, 5)
            assert received.is_set() and stopped.is_set() and host.stop_confirmed
            assert lost.value.disposition == "completed" and host.pending_action_id == lost.value.action_id
            assert (await host.observe()).pose.x == .25
    finally:
        reader.close()
        process.terminate()
        process.join(5)
        process.close()
