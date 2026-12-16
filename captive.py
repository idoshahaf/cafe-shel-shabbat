"""Answer setup clients' DNS requests with the local portal address."""
import socket
import struct


def dns_reply(query, ip):
    # Accept one uncompressed question. Drop any EDNS options after it.
    if len(query) < 17 or query[2] & 0xf8 or query[4:6] != b"\x00\x01":
        return
    end = 12
    while end < len(query) and query[end]:
        size = query[end]
        if size > 63:
            return
        end += size + 1
    if end - 12 >= 255 or end + 5 > len(query):
        return
    end += 5  # root label, type and class
    answer = b""
    if query[end - 4:end] == b"\x00\x01\x00\x01":  # IN A
        # Point to the original name. A zero TTL keeps this mapping local to setup.
        answer = struct.pack(">HHHIH", 0xc00c, 1, 1, 0, 4) + ip
    # Return an empty success for AAAA and other record types.
    flags = 0x8400 | ((query[2] & 1) << 8)
    header = struct.pack(">HHHHH", flags, 1, int(bool(answer)), 0, 0)
    return query[:2] + header + query[12:end] + answer


class PortalDNS:
    def __init__(self, address):
        self.ip = bytes(int(part) for part in address.split("."))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((address, 53))
            self.sock.setblocking(False)
        except OSError:
            self.sock.close()
            raise

    def poll(self):
        for _ in range(5):
            try:
                query, peer = self.sock.recvfrom(512)
                reply = dns_reply(query, self.ip)
                if reply:
                    self.sock.sendto(reply, peer)
            except OSError:
                return

    def close(self):
        self.sock.close()
