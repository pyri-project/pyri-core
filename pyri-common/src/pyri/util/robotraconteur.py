import RobotRaconteur as RR
import numpy as np
import socket


def _numpy_to_plain(d):
    if d.dtype.names is not None:
        # A structured array (a Robot Raconteur namedarray, such as com.robotraconteur.uuid.UUID): its records as
        # dicts of their fields
        if d.ndim == 0:
            return _record_to_plain(d[()])
        return [_numpy_to_plain(x) if isinstance(x, np.ndarray) else _record_to_plain(x) for x in d]
    return _sequence_to_plain(d.tolist())


def _record_to_plain(r):
    return {n: robotraconteur_data_to_plain(r[n]) for n in r.dtype.names}


def _sequence_to_plain(d):
    """A list or tuple, such as from ndarray.tolist(), with the numpy values left in it made plain"""
    return [robotraconteur_data_to_plain(x) for x in d]


def _varvalue_to_plain(d):
    return robotraconteur_data_to_plain(d.data)


def _struct_to_plain(d):
    ret = dict()
    fields = dir(d)
    for f in fields:
        if f.startswith("_"):
            continue
        if f.lower().startswith("rr"):
            continue
        ret[f] = robotraconteur_data_to_plain(getattr(d, f))

    return ret


def _dict_to_plain(d):
    ret = dict()
    for k, v in d.items():
        ret[k] = robotraconteur_data_to_plain(v)
    return ret


def robotraconteur_data_to_plain(d):
    """Robot Raconteur data (a structure, VarValue, list, map, array, ...) as plain Python data: dicts, lists, str,
    int, float, bool, complex and None. A structure is a dict of its fields, a structured array (namedarray) a list of
    dicts of its fields (a dict for a single record), and an array a list (of lists). Values of other types are None"""
    if d is None:
        return None

    if isinstance(d, RR.RobotRaconteurStructure):
        return _struct_to_plain(d)

    if isinstance(d, RR.VarValue):
        return _varvalue_to_plain(d)

    if isinstance(d, (list, tuple)):
        return _sequence_to_plain(d)

    if isinstance(d, dict):
        return _dict_to_plain(d)

    if isinstance(d, (str, bool, int, float, complex)):
        return d

    if isinstance(d, np.ndarray):
        return _numpy_to_plain(d)

    if isinstance(d, np.void) and d.dtype.names is not None:
        return _record_to_plain(d)

    if isinstance(d, np.generic):
        return robotraconteur_data_to_plain(d.item())

    if isinstance(d, (bytes, bytearray, memoryview)):
        return list(bytes(d))

    return None


def add_default_ws_origins(tcp_transport, port=-1, localhost=True, local_adapter_ips=True, hostname=True):

    if port == -1:
        port = tcp_transport.GetListenPort()

    if localhost:
        if port == 80:
            tcp_transport.AddWebSocketAllowedOrigin("http://localhost")
            tcp_transport.AddWebSocketAllowedOrigin("http://127.0.0.1")
        if port == 443:
            tcp_transport.AddWebSocketAllowedOrigin("https://localhost")
            tcp_transport.AddWebSocketAllowedOrigin("https://127.0.0.1")

        tcp_transport.AddWebSocketAllowedOrigin(f"http://localhost:{port}")
        tcp_transport.AddWebSocketAllowedOrigin(f"https://localhost:{port}")

        tcp_transport.AddWebSocketAllowedOrigin(f"http://127.0.0.1:{port}")
        tcp_transport.AddWebSocketAllowedOrigin(f"https://127.0.0.1:{port}")

    if hostname:
        h = socket.gethostname()

        if port == 80:
            tcp_transport.AddWebSocketAllowedOrigin(f"http://{h}")
        if port == 443:
            tcp_transport.AddWebSocketAllowedOrigin(f"https://{h}")

        tcp_transport.AddWebSocketAllowedOrigin(f"http://{h}:{port}")
        tcp_transport.AddWebSocketAllowedOrigin(f"https://{h}:{port}")

    if local_adapter_ips:
        # Imported here: pyri-common is also used in the browser (Pyodide), which has no network adapters
        import ifaddr

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if not ip.is_IPv4:
                    continue
                addr = ip.ip
                if addr == "127.0.0.1":
                    # Include localhost using the "localhost" option
                    continue

                if port == 80:
                    tcp_transport.AddWebSocketAllowedOrigin(f"http://{addr}")
                if port == 443:
                    tcp_transport.AddWebSocketAllowedOrigin(f"https://{addr}")

                tcp_transport.AddWebSocketAllowedOrigin(f"http://{addr}:{port}")
                tcp_transport.AddWebSocketAllowedOrigin(f"https://{addr}:{port}")
