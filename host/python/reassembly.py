"""Offline receiver state for the ordered C0 mixed-rate transport."""

from dataclasses import dataclass

from codec import Lane, MASK32, Part
from window_budget import WINDOW_TICKS


@dataclass(frozen=True)
class Window:
    tick: int
    cohort: int
    missing_parts: tuple[int, ...]
    lanes: tuple[Lane, ...]
    lane_events: tuple[tuple[int, str], ...]


class Reassembly:
    def __init__(self):
        self.parts = []
        self.last_sequence = None
        self.origin_tick = None
        self.finished_tick = None
        self.transport_gaps = 0
        self.lane_endpoints = {}

    def push(self, part: Part):
        """Accept one validated part in transport order. Return windows that can be emitted."""
        if self.origin_tick is not None and (part.tick - self.origin_tick) % WINDOW_TICKS:
            raise ValueError("Window tick is not aligned")
        if self.finished_tick is not None and part.tick <= self.finished_tick:
            raise ValueError("Window already emitted")
        gaps = 0
        if self.last_sequence is not None:
            delta = (part.sequence - self.last_sequence) & MASK32
            if not 0 < delta < 1 << 31:
                raise ValueError("Duplicate or reversed aggregate sequence")
            gaps = delta - 1
        windows = []
        if self.parts:
            first, previous = self.parts[0], self.parts[-1]
            if part.tick < first.tick:
                raise ValueError("Window order reversed")
            if part.tick == first.tick:
                seen = 0
                for previous_part in self.parts:
                    seen |= previous_part.present
                if (part.cohort != first.cohort or part.count != first.count or part.index <= previous.index
                        or part.present & seen or part.sequence != ((previous.sequence + part.index - previous.index) & MASK32)):
                    raise ValueError("Inconsistent parts in one window")
            else:
                windows.append(self.flush())
        if self.origin_tick is None:
            self.origin_tick = part.tick
        self.last_sequence = part.sequence
        self.transport_gaps += gaps
        self.parts.append(part)
        if part.index == part.count - 1:
            windows.append(self.flush())
        return windows

    def flush(self):
        """Close the pending window, including after an end-of-stream or timeout."""
        if not self.parts:
            return None
        first = self.parts[0]
        seen = {part.index for part in self.parts}
        missing = tuple(index for index in range(first.count) if index not in seen)
        lanes = tuple(sorted((lane for part in self.parts for lane in part.lanes), key=lambda lane: lane.lane))
        events = []
        for lane in lanes:
            prior = self.lane_endpoints.get(lane.lane)
            if prior is not None:
                if prior.epoch != lane.epoch:
                    events.append((lane.lane, "epoch_change"))
                else:
                    if lane.sequence != ((prior.sequence + len(prior.iq) // 4) & MASK32):
                        events.append((lane.lane, "lane_sequence_gap"))
                    if lane.dropped != prior.dropped:
                        events.append((lane.lane, "fpga_drop_counter_advance"))
            self.lane_endpoints[lane.lane] = lane
        for lane_id in tuple(self.lane_endpoints):
            if not first.cohort & (1 << lane_id):
                self.lane_endpoints.pop(lane_id)
        self.parts.clear()
        self.finished_tick = first.tick
        return Window(first.tick, first.cohort, missing, lanes, tuple(events))
