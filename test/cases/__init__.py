# Puts ../src on sys.path so the tests run against the working copy
import os
import sys

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'src')
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

# The tests never use the network: services are answered from captures in
# ../fixtures.  A test that tries to connect fails, rather than quietly
# asking a real service.  XLIBRIS_LIVE_TESTS=1 allows it, for the live
# checks.
if os.environ.get('XLIBRIS_LIVE_TESTS') != '1':
    import socket

    _LOCAL = ('localhost', '127.0.0.1', '::1', '', None)

    def _host(address):
        return address[0] if isinstance(address, tuple) else None

    def _refuse(host):
        raise OSError('The tests may not use the network, here %s (XLIBRIS_LIVE_TESTS=1 allows it)' % host)

    def _guard(original, host_of):
        def guarded(*args, **kwargs):
            host = host_of(*args, **kwargs)
            # Unix sockets and this machine, as the proxy tests use, are fine
            if host not in _LOCAL and not (isinstance(host, str) and host.startswith('127.')):
                _refuse(host)
            return original(*args, **kwargs)
        return guarded

    socket.create_connection = _guard(socket.create_connection, lambda address, *a, **k: _host(address))
    socket.getaddrinfo = _guard(socket.getaddrinfo, lambda host, *a, **k: host)
    socket.socket.connect = _guard(socket.socket.connect,
                                   lambda self, address: _host(address) if self.family != socket.AF_UNIX else None)
    socket.socket.connect_ex = _guard(socket.socket.connect_ex,
                                      lambda self, address: _host(address) if self.family != socket.AF_UNIX else None)
