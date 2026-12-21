"""Local-time coffee rules and one wake/brew sequence at a time."""
import os
import time
from machine import Pin

from days import DAY_TYPES, day_types

MAX_RULES = 8
LAST_RUN = "last-brew.txt"
PULSE_MS = 500


def validate_rules(rules):
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError("Use up to %d rules." % MAX_RULES)
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("Invalid rule.")
        name = rule.get("name", "")
        if not isinstance(name, str) or len(name.encode()) > 48:
            raise ValueError("Choose a shorter rule name (48 bytes maximum).")
        when = rule.get("time", "")
        if (not isinstance(when, str) or len(when) != 5 or when[2] != ":"
                or not when[:2].isdigit() or not when[3:].isdigit()
                or int(when[:2]) > 23 or int(when[3:]) > 59):
            raise ValueError("Choose a time in HH:MM format.")
        days = rule.get("days")
        if (not isinstance(days, list) or not days or len(days) > len(DAY_TYPES)
                or any(d not in DAY_TYPES for d in days)):
            raise ValueError("Choose at least one day type.")
        if rule.get("drink") not in ("espresso", "lungo"):
            raise ValueError("Choose Espresso or Lungo.")
        if not isinstance(rule.get("enabled"), bool):
            raise ValueError("Choose whether the rule is enabled.")
        if any(key not in ("name", "time", "drink", "days", "enabled") for key in rule):
            raise ValueError("Unknown rule field.")
        rule["name"] = name.strip()
    return rules


def press(pin, mode="active_low"):
    # Both modes idle with the output released. Only drive high for a pulse
    # when the load is connected between the GPIO and GND.
    try:
        if mode == "active_high":
            pin.init(Pin.OUT, value=1)
        else:
            pin.value(0)
        time.sleep_ms(PULSE_MS)
    finally:
        if mode == "active_high":
            pin.init(Pin.OPEN_DRAIN, value=1)
        else:
            pin.value(1)


class Scheduler:
    def __init__(self):
        self.d1 = Pin(5, Pin.OPEN_DRAIN, value=1)
        self.d2 = Pin(4, Pin.OPEN_DRAIN, value=1)
        self.pending = None
        self.checked = None
        self.write_failed = False
        try:
            with open(LAST_RUN) as f:
                self.last_run = int(f.read())
        except OSError as exc:
            self.last_run = -1 if exc.args[0] == 2 else None  # ENOENT on first use
        except ValueError:
            self.last_run = None
        if self.last_run is None:
            print("Scheduling paused: cannot read", LAST_RUN)

    def poll(self, cfg, on_start=None):
        minute = time.time() // 60 + cfg["tz_offset_min"]
        if self.pending:
            self.checked = minute
            rule, pin, deadline = self.pending
            if rule not in cfg["rules"]:
                self.pending = None
            elif time.ticks_diff(time.ticks_ms(), deadline) >= 0:
                self.pending = None
                # Recheck after a clock adjustment or delayed warm-up.
                local = time.gmtime(minute * 60)
                if local[0] >= 2024 and day_types(local):
                    press(pin, cfg["output_mode"])
            return

        if minute == self.checked or self.last_run is None or minute <= self.last_run:
            return
        self.checked = minute
        # After a failed claim, check for recovery once per minute. Never
        # replace the last successful run or replay a missed drink here.
        if self.write_failed:
            try:
                with open(LAST_RUN + ".tmp", "w") as f:
                    f.write(str(minute))
                os.remove(LAST_RUN + ".tmp")
                self.write_failed = False
            except OSError:
                pass
        local = time.gmtime(minute * 60)
        if local[0] < 2024:
            return
        when = "%02d:%02d" % (local[3], local[4])
        for rule in cfg["rules"]:
            if not rule["enabled"] or rule["time"] != when:
                continue
            today = day_types(local)
            if not any(day in today for day in rule["days"]):
                continue
            # Skip even the wake press if the brew would land on Yom Kippur.
            brew_at = time.time() + cfg["tz_offset_min"] * 60 + cfg["warmup_s"]
            if not day_types(time.gmtime(brew_at)):
                return
            # Claim this local minute before waking the machine. A reset or
            # overlapping rule must never start the same cycle twice.
            try:
                with open(LAST_RUN + ".tmp", "w") as f:
                    f.write(str(minute))
                os.rename(LAST_RUN + ".tmp", LAST_RUN)
            except OSError as exc:
                self.write_failed = True
                print("Skipping brew, could not record run:", exc)
                return
            self.write_failed = False
            self.last_run = minute
            espresso, lungo = self.d1, self.d2
            if cfg["espresso_pin"] == "D2":
                espresso, lungo = lungo, espresso
            pin = espresso if rule["drink"] == "espresso" else lungo
            if on_start is not None:
                on_start(cfg)
            deadline = time.ticks_add(time.ticks_ms(), cfg["warmup_s"] * 1000)
            press(self.d1, cfg["output_mode"])
            self.pending = (rule, pin, deadline)
            return
