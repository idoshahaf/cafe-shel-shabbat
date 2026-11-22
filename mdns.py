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

    def _answer(self):
        return self.name + struct.pack(">HHIH", 1, 0x8001, self.ttl, 4) + self.ip

    def announce(self):
        try:
            self.s.sendto(struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + self._answer(), GROUP)
        except OSError:
            pass

    def _questions(self, data):
        """Yield (name_bytes, qtype, raw_question) for each question in the packet."""
        qd = struct.unpack(">H", data[4:6])[0]
        i = 12
        for _ in range(qd):
            start = i
            while data[i]:
                if data[i] & 0xC0:  # compressed name: not expected in questions
                    return
                i += data[i] + 1
            i += 1
            qtype, _cls = struct.unpack(">HH", data[i:i + 4])
            i += 4
            yield data[start:i - 4].lower(), qtype, data[start:i]

    def poll(self):
        for _ in range(5):
            try:
                data, addr = self.s.recvfrom(512)
            except OSError:
                return
            try:
                if len(data) < 12 or data[2] & 0x80:  # too short, or a response
                    continue
                for qname, qtype, raw in self._questions(data):
                    if qname == self.name and qtype in (1, 255):
                        if addr[1] == 5353:
                            pkt = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + self._answer()
                            self.s.sendto(pkt, GROUP)
                        else:  # legacy unicast resolver: echo id and question
                            pkt = data[:2] + struct.pack(">HHHHH", 0x8400, 1, 1, 0, 0) + raw + self._answer()
                            self.s.sendto(pkt, addr)
                        break
            except Exception as e:
                print("mdns error:", e)
