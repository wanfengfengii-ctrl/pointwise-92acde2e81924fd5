import argparse
from pathlib import Path
from threading import Event

from exhibit import SIDES, BusinessError, encode
from show.runtime import Exhibition, request_json
from tests.workflow import Workflow


class FixtureExhibition(Exhibition):
    def desk_routes(self):
        routes = super().desk_routes()
        routes["GET", "/health"] = self.health
        return routes

    def health(self, query):
        if any(role not in self.services for role in ("desk", *SIDES)):
            raise BusinessError("not_ready", "Exhibition is starting", 503)
        return {"ready": True, "screens": dict(self.screen_ports)}


def serve(host, port, data):
    if host != "127.0.0.1":
        raise SystemExit("Use loopback host 127.0.0.1")
    exhibition = FixtureExhibition(data)
    try:
        exhibition.start("desk", port)
        for side in SIDES:
            exhibition.start(side)
        Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        exhibition.close()


def prepare_cut(app):
    app.open(beats=(11, 12, 14))
    delivery = app.pulse(11)["delivery"]
    app.receive(delivery["right"]["report"])
    review = app.receive(delivery["left"]["report"])["review"]
    if (review["status"], review["proof"]) != ("reconciled", app.proof("A")):
        raise AssertionError(f"Expected A reconciled at beat 11, got {review}")
    app.stage_pair("B")
    selection = app.select()
    if (selection["status"], selection["proof"]) != ("confirmed", app.proof("B")):
        raise AssertionError(f"Expected B confirmed at beat 12, got {selection}")


def hold_post(app, role, path, payload):
    """Forward a real HTTP request and keep its response with the relay."""
    port = app.stack.services[role].port
    reply = request_json(port, "POST", path, payload)

    def release():
        return reply

    return release


def observe(probe_v1):
    with Workflow() as app:
        prepare_cut(app)
        body = {"session": app.session, "beat": 12, "deliver": False}
        if probe_v1:
            body["guarded"] = True
        signal = app.desk("POST", "/pulses", body)["pulse"]
        if app.lookup("/pulses", 12)["pulse"] != signal:
            raise AssertionError("Beat 12 changed on readback")
        if probe_v1:
            # The guarded signal is never allowed on the ordinary public path.
            refused = app.deliver("right", signal, status=409)
            if refused["error"]["code"] != "guarded_signal_blocked":
                raise AssertionError(f"Expected guarded_signal_blocked, got {refused}")
            guarded = {"guarded": True, "blocked_on_public_pulse": True,
                       "next_beat_held": app.pulse(14, deliver=False, status=202)["error"]["code"]}
            print(encode({"probe_v1": guarded}))
            return
        release = hold_post(app, "right", "/public-pulse", signal)
        left_previous = app.lookup("/local-actual", 11, role="left")["actual"]
        app.lookup("/local-actual", 12, role="left", status=404)
        right = app.lookup("/local-actual", 12, role="right")
        following = app.pulse(14, deliver=False)["pulse"]
        observed = {"left": left_previous["origin"]["proof"],
                    "right": right["actual"]["origin"]["proof"],
                    "guarded": signal.get("guarded", False), "next": following["beat"]}
        expected = {"left": app.proof("A"), "right": app.proof("B"), "guarded": False, "next": 14}
        if observed != expected or following["previous"] != 12:
            raise AssertionError(f"Expected {expected} with previous beat 12, got {observed}")
        app.restart("right")
        if app.deliver("right", signal) != right or release() != (200, right):
            raise AssertionError("Beat 12 right output changed after restart")
        left = app.deliver("left", signal)
        app.receive(right["report"])
        review = app.receive(left["report"])["review"]
        if (review["status"], review["proof"]) != ("reconciled", app.proof("B")):
            raise AssertionError(f"Expected B reconciled at beat 12, got {review}")
        print(encode({"right_first": observed, "review12": review}))


def main():
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest="command", required=True)
    launcher = subcommands.add_parser("serve")
    launcher.add_argument("--host", required=True)
    launcher.add_argument("--port", type=int, required=True)
    launcher.add_argument("--data", type=Path, required=True)
    observation = subcommands.add_parser("observe")
    observation.add_argument("--probe-v1", action="store_true")
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.host, args.port, args.data)
    else:
        observe(args.probe_v1)


if __name__ == "__main__":
    main()
