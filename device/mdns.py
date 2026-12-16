"""Minimal mDNS responder: answers A queries for <hostname>.local with our IP."""
import socket
import struct

GROUP = ("224.0.0.251", 5353)


def _name(host):
    out = b""
    for label in (host + ".local").split("."):
        out += bytes([len(label)]) + label.encode()
    return out + b"\x00"


class MDNS:
    def __init__(self, hostname, ip, ttl=120):
        self.name = _name(hostname.lower())
        self.ip = bytes(int(x) for x in ip.split("."))
        self.ttl = ttl
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", 5353))
        # group + interface 0.0.0.0 (the other formats give EINVAL on ESP8266)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, bytes([224, 0, 0, 251, 0, 0, 0, 0]))
        s.setblocking(False)
        self.s = s
        self.announce()

    def _answer(self, legacy=False):
        # Legacy DNS clients need a short TTL and no mDNS cache-flush bit.
        cls, ttl = (1, min(self.ttl, 10)) if legacy else (0x8001, self.ttl)
        return self.name + struct.pack(">HHIH", 1, cls, ttl, 4) + self.ip

    def announce(self):
        try:
            self.s.sendto(struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + self._answer(), GROUP)
        except OSError:
            pass

    def _questions(self, data):
        """Decode questions, including names shared by IPv4 and IPv6 queries."""
        qd = struct.unpack(">H", data[4:6])[0]
        i = 12
        for _ in range(qd):
            name = b""
            resume = None
            limit = i
            while i < len(data):
                size = data[i]
                if size & 0xc0 == 0xc0:
                    if i + 1 >= len(data):
                        return
                    pointer = ((size & 63) << 8) | data[i + 1]
                    if not 12 <= pointer < limit:
                        return
                    if resume is None:
                        resume = i + 2
                    i = limit = pointer
                    continue
                if size > 63 or len(name) + size + 1 > 255:
                    return
                name += data[i:i + size + 1]
                i += size + 1
                if size == 0:
                    break
            else:
                return
            if resume is not None:
                i = resume
            if i + 4 > len(data):
                return
            qtype, qclass = struct.unpack(">HH", data[i:i + 4])
            i += 4
            yield name, qtype, qclass

    def poll(self):
        for _ in range(5):
            try:
                data, addr = self.s.recvfrom(512)
            except OSError:
                return
            try:
                if len(data) < 12 or data[2] & 0x80:  # too short, or a response
                    continue
                for name, qtype, qclass in self._questions(data):
                    if name.lower() != self.name or qtype not in (1, 255) or qclass & 0x7fff not in (1, 255):
                        continue
                    if addr[1] != 5353:
                        question = name + struct.pack(">HH", qtype, qclass)
                        header = data[:2] + struct.pack(">HHHHH", 0x8400, 1, 1, 0, 0)
                        self.s.sendto(header + question + self._answer(legacy=True), addr)
                    else:
                        # Some Wi-Fi networks deliver queries but drop multicast
                        # replies. Send a direct copy as well for these clients.
                        pkt = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + self._answer()
                        self.s.sendto(pkt, addr)
                        if not qclass & 0x8000:
                            self.s.sendto(pkt, GROUP)
                    break
            except Exception as e:
                print("mdns error:", e)
