"""A dev check: play Otomime for Mac on a socket, send one utterance to a running Hermes gateway with the plugin, and
print the frames that come back (types, ids, states and text lengths only, never text)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
from fakemac import FakeMac  # noqa: E402


async def main(path: str, utterance: str, wait_s: float) -> int:
    mac = FakeMac(path)
    await mac.start()
    try:
        await mac.wait_for("hello", timeout=120)
        print("hello", flush=True)
        await mac.push({"t": "utterance", "id": "u1", "text": utterance, "source": "voice"})
        say = await mac.wait_for("say", timeout=wait_s)
        await asyncio.sleep(30)  # anything spoken after the reply (a streamed duplicate) shows up here
        for frame in mac.frames:
            detail = frame.get("state") or (f"{len(frame['text'])} chars, lang {frame.get('lang')}" if "text" in frame else "")
            print(frame["t"], detail, flush=True)
        says = len(mac.of("say"))
        print(f"spoken replies: {says}", flush=True)
        return 0 if says == 1 else 1
    except asyncio.TimeoutError:
        print("timed out; frames:", [f["t"] for f in mac.frames], flush=True)
        return 1
    finally:
        await mac.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 180)))
