import argparse
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import parse_qs, urlsplit

from art.http import handle_proof_create, handle_proof_read
from art.proofs import ProofStore
from exhibit import SIDES, BusinessError, decode, encode
from guarded.close import GuardCloseStore, handle_guarded_close
from review.http import handle_read, handle_receive
from review.inbox import ActualInbox
from screen.http import (accept_local_claim, accept_public_pulse, handle_guarded_cut,
                         handle_local_actual, handle_opening_install, handle_stage)
from guarded.cut import GuardCutStore
from screen.pages import ScreenPages
from session.http import handle_later_arrangement, handle_program_read, handle_session_open
from session.program import ProgramStore
from show.commitment import ShowLedger
from show.http import (handle_preparation, handle_pulse, handle_pulse_lookup,
                       handle_select, handle_selection_lookup)


MAX_BODY = 1024 * 1024


def build_handler(routes):
    class JsonHandler(BaseHTTPRequestHandler):
        def log_message(self, template, *args):
            pass

        def do_GET(self):
            self.respond('GET')

        def do_POST(self):
            self.respond('POST')

        def read_body(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    raise ValueError('invalid body length')
                body = decode(self.rfile.read(length))
            except (ValueError, RecursionError) as error:
                raise BusinessError('invalid_json', 'Expected a JSON object of at most 1 MiB') from error
            if not isinstance(body, dict):
                raise BusinessError('invalid_json', 'Expected a JSON object')
            return body

        def respond(self, method):
            try:
                target = urlsplit(self.path)
                route = routes.get((method, target.path))
                if route is None:
                    raise BusinessError('unknown_route', 'No such endpoint', 404)
                if method == 'POST':
                    arguments = self.read_body()
                else:
                    query = parse_qs(target.query, keep_blank_values=True)
                    if any(len(values) != 1 for values in query.values()):
                        raise BusinessError('invalid_query', 'Each query parameter may appear only once')
                    arguments = {name: values[0] for name, values in query.items()}
                payload, status = route(arguments), 200
            except BusinessError as error:
                payload, status = {'error': {**error.as_dict(), **error.extra}}, error.status
            data = encode(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return JsonHandler


def request_json(port, method, path, body=None):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        data = encode(body).encode('utf-8') if body is not None else None
        connection.request(method, path, data, {'Content-Type': 'application/json'})
        response = connection.getresponse()
        return response.status, decode(response.read())
    finally:
        connection.close()


def provision_opening(registration, send):
    session = registration.receipt['session']
    unavailable = []
    for side in SIDES:
        body = {'session': session, 'page': registration.pages[side].as_dict()}
        try:
            send(side, '/opening-install', body)
        except BusinessError as error:
            if error.status != 503:
                raise
            unavailable.append(side)
    if unavailable:
        raise BusinessError('opening_incomplete', f'Retry opening for: {", ".join(unavailable)}', 503)


def deliver_public_pulse(signal, send):
    results = {}
    for side in SIDES:
        try:
            result = send(side, '/public-pulse', signal)
        except BusinessError as error:
            results[side] = {'status': 'pending', 'error': error.as_dict()}
        else:
            results[side] = {'status': 'displayed', **result}
    return results


class LocalService:
    def __init__(self, routes, port=0):
        self.server = ThreadingHTTPServer(('127.0.0.1', port), build_handler(routes))
        self.port = self.server.server_address[1]
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class Exhibition:
    def __init__(self, root, screen_ports=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.services = {}
        self.screen_ports = dict(screen_ports or {})

    def start(self, role, port=0):
        if role in self.services:
            raise ValueError(f'{role} is already listening')
        if role == 'desk':
            routes = self.desk_routes()
        elif role in SIDES:
            routes = self.screen_routes(role)
        else:
            raise ValueError(f'Unknown service role {role}')
        service = LocalService(routes, port)
        self.services[role] = service
        if role in SIDES:
            self.screen_ports[role] = service.port
        return service.port

    def stop(self, role):
        self.services.pop(role).close()

    def close(self):
        for role in reversed(tuple(self.services)):
            self.stop(role)

    def send_screen(self, side, path, body):
        port = self.screen_ports.get(side)
        if port is None:
            raise BusinessError('screen_unavailable', f'{side} has no configured address', 503)
        try:
            status, reply = request_json(port, 'POST', path, body)
        except (OSError, http.client.HTTPException) as error:
            raise BusinessError('screen_unavailable', f'{side} screen did not reply', 503) from error
        if status != 200:
            error = reply['error']
            raise BusinessError(error['code'], error['message'], status)
        return reply

    def desk_routes(self):
        proofs = ProofStore(self.root / 'proofs.sqlite3')
        programs = ProgramStore(self.root / 'programs.sqlite3', proofs)
        ledger = ShowLedger(self.root / 'show.sqlite3')
        inbox = ActualInbox(self.root / 'review.sqlite3')
        closes = GuardCloseStore(self.root / 'guard-close.sqlite3')

        def install(registration):
            provision_opening(registration, self.send_screen)

        def claim(side, body):
            return self.send_screen(side, '/claim', body)

        def deliver(signal):
            return deliver_public_pulse(signal, self.send_screen)

        return {
            ('POST', '/proofs'): lambda body: handle_proof_create(body, proofs),
            ('GET', '/proofs'): lambda query: handle_proof_read(query, proofs),
            ('POST', '/sessions'): lambda body: handle_session_open(body, programs, proofs, install),
            ('GET', '/sessions'): lambda query: handle_program_read(query, programs),
            ('POST', '/arrangements'): lambda body: handle_later_arrangement(body, programs),
            ('POST', '/preparations'): lambda body: handle_preparation(body, proofs, programs, ledger),
            ('POST', '/selections'): lambda body: handle_select(body, proofs, programs, ledger, claim),
            ('GET', '/selections'): lambda query: handle_selection_lookup(query, ledger),
            ('POST', '/pulses'): lambda body: handle_pulse(body, programs, ledger, deliver, inbox),
            ('GET', '/pulses'): lambda query: handle_pulse_lookup(query, programs, ledger),
            ('POST', '/actuals'): lambda body: handle_receive(body, programs, proofs, inbox),
            ('GET', '/reviews'): lambda query: handle_read(query, programs, inbox),
            ('POST', '/guarded-close'): lambda body: handle_guarded_close(
                body, closes, ledger, inbox, programs, proofs),
        }

    def screen_routes(self, side):
        pages = ScreenPages(self.root / f'{side}.sqlite3', side)
        proofs = ProofStore(self.root / 'proofs.sqlite3', initialize=False)
        cuts = GuardCutStore(self.root / f'{side}.sqlite3', side, proofs)
        programs = ProgramStore(self.root / 'programs.sqlite3', proofs, initialize=False)
        return {
            ('POST', '/opening-install'): lambda body: handle_opening_install(body, pages),
            ('POST', '/stage'): lambda body: handle_stage(body, proofs, programs, pages),
            ('POST', '/claim'): lambda body: accept_local_claim(body, pages),
            ('POST', '/public-pulse'): lambda body: accept_public_pulse(body, pages),
            ('POST', '/guarded-cut'): lambda body: handle_guarded_cut(body, pages, cuts),
            ('GET', '/local-actual'): lambda query: handle_local_actual(query, pages),
        }


def main():
    parser = argparse.ArgumentParser(description='Local dual-screen exhibition service')
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--role', choices=('all', 'desk', *SIDES), default='all')
    parser.add_argument('--desk-port', type=int, default=8050)
    parser.add_argument('--left-port', type=int, default=8051)
    parser.add_argument('--right-port', type=int, default=8052)
    args = parser.parse_args()
    ports = {'desk': args.desk_port, 'left': args.left_port, 'right': args.right_port}
    exhibition = Exhibition(args.data, {side: ports[side] for side in SIDES})
    try:
        roles = (*SIDES, 'desk') if args.role == 'all' else (args.role,)
        listening = {role: exhibition.start(role, ports[role]) for role in roles}
        print(encode({'listening': listening}), flush=True)
        Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        exhibition.close()


if __name__ == '__main__':
    main()
