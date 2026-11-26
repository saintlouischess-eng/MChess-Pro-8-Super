//! Publish a complete root iteration once per depth. A full-root worker can
//! supply it directly. Disjoint groups can supply an exact winner plus
//! coverage of every alternative. Helpers never adopt the result they produce.
const std = @import("std");
const rs = @import("rootsearch.zig");

pub const Result = struct {
    score: i16,
    best: [4]u8,
    captured: u8,
    check: u8,
    state_7242: [6]u8,
    pv: [37]u16,
    len: i8,
    reached: u8,
    sel_ply: i16,
    count: u8,
    moves: [rs.max_root_moves][4]u8,
    scores: [rs.max_root_moves]i16,

    pub fn apply(r: *const Result, st: *rs.RootState) void {
        const n = r.count;
        @memcpy(st.root_moves[0..n], r.moves[0..n]);
        @memcpy(st.root_scores[0..n], r.scores[0..n]);
        st.root_move_number.* = n;
        st.depth_reached.* = r.reached;
        st.root_score.* = r.score;
        st.best_move.* = r.best;
        st.best_captured.* = r.captured;
        st.best_check.* = r.check;
        st.state_7242.* = r.state_7242;
        st.pv_length.* = r.len;
        const len: usize = @intCast(r.len);
        @memcpy(st.pv[0..len], r.pv[0..len]);
        st.fail_high_pending.* = 0;
        st.later_fail_high.* = 0;
    }
};

pub const Team = struct {
    const Slot = struct { status: std.atomic.Value(u8) = .init(0), result: Result = undefined };
    pub const Group = struct {
        ready: std.atomic.Value(bool) = .init(false),
        upper: std.atomic.Value(i16) = .init(32767),
        score: i16 = 0,
        best: [4]u8 = undefined,
        captured: u8 = 0,
        check: u8 = 0,
        state_7242: [6]u8 = undefined,
        reached: u8 = 0,
        sel_ply: i16 = 0,
        len: u8 = 0,
        pv: [37]u16 = undefined,
    };
    slots: [36]Slot = @splat(.{}),
    groups: [36][31]Group = @splat(@splat(.{})),
    group_completions: [36]std.atomic.Value(u8) = @splat(.init(0)),
    best_score: [36]std.atomic.Value(i16) = @splat(.init(-32768)),
    group_count: u8 = 0,
    original: [rs.max_root_moves][4]u8 = undefined,
    frontier: std.atomic.Value(i8) = .init(0),
    deepest: std.atomic.Value(i8) = .init(0),
    root_count: usize = 0,
    keys: [rs.max_root_moves]u32 = undefined,

    fn sortedKeys(out: []u32, moves: []const [4]u8) void {
        for (moves, out) |m, *k| k.* = @as(u32, m[0]) | @as(u32, m[1]) << 8 | @as(u32, m[2]) << 16;
        std.mem.sort(u32, out, {}, std.sort.asc(u32));
    }
    pub fn initMoves(t: *Team, moves: []const [4]u8) void {
        t.root_count = moves.len;
        @memcpy(t.original[0..moves.len], moves);
        sortedKeys(t.keys[0..moves.len], moves);
    }
    pub fn bestAtLeast(t: *const Team, min_depth: i8) ?struct { d: i8, result: *const Result } {
        const d = t.deepest.load(.acquire);
        if (d < min_depth) return null;
        return .{ .d = d, .result = t.get(d).? };
    }

    pub fn get(t: *const Team, d: i8) ?*const Result {
        if (d < 1 or d >= t.slots.len) return null;
        const slot = &t.slots[@intCast(d)];
        return if (slot.status.load(.acquire) == 2) &slot.result else null;
    }
    pub fn groupFor(t: *const Team, depth: i8, move: [4]u8) ?*const Group {
        if (depth < 4 or depth >= t.slots.len or t.group_count == 0) return null;
        const d: usize = @intCast(depth);
        if (t.group_completions[d].load(.monotonic) == 0) return null;
        for (t.original[0..t.root_count], 0..) |m, i| {
            if (!std.mem.eql(u8, move[0..3], m[0..3])) continue;
            const g = &t.groups[d][i % t.group_count];
            return if (g.ready.load(.acquire)) g else null;
        }
        return null;
    }
    fn covered(st: *const rs.RootState) bool {
        const d = st.depth.*;
        return d >= 3 and d < 36 and st.level.* == 3 and st.stop.* == 0 and st.search_over.* == 0 and
            st.excluded_count.* == 0 and st.mate_mode.* == 0 and st.ply_ceiling.* == st.default_ceiling.* and
            (st.random_off.* != 0 or st.random_limit.* == 0) and
            st.legal_count.* > 0 and st.root_move_number.* == @as(u8, @intCast(st.legal_count.*));
    }
    fn complete(st: *const rs.RootState, score: i16, lo: i16) bool {
        if (!covered(st) or score <= lo or score <= -19700 or score >= 19700 or
            st.pv_length.* < 1 or st.pv_length.* > 37) return false;
        const best = st.best_move.*;
        const best_key = @as(u16, best[0]) | (@as(u16, best[1]) << 8);
        return (st.pv[0] & 0x7f7f) == best_key;
    }
    pub fn publish(t: *Team, st: *const rs.RootState, score: i16, lo: i16, hi: i16, sel_ply: i16) void {
        if (!complete(st, score, lo) or score >= hi) return;
        const d = st.depth.*;
        const best = st.best_move.*;
        const slot = &t.slots[@intCast(d)];
        const n: u8 = @intCast(st.legal_count.*);
        if (slot.status.load(.monotonic) != 0 or n != t.root_count) return;
        var keys: [rs.max_root_moves]u32 = undefined;
        sortedKeys(keys[0..n], st.root_moves[0..n]);
        if (!std.mem.eql(u32, keys[0..n], t.keys[0..n])) return;
        if (slot.status.cmpxchgStrong(0, 1, .monotonic, .monotonic) != null) return;
        const r = &slot.result;
        r.count = n;
        r.score = score;
        r.best = best;
        r.captured = st.best_captured.*;
        r.check = st.best_check.*;
        r.reached = st.depth_reached.*;
        r.sel_ply = sel_ply;
        r.state_7242 = st.state_7242.*;
        r.len = st.pv_length.*;
        const len: usize = @intCast(r.len);
        @memcpy(r.pv[0..len], st.pv[0..len]);
        @memcpy(r.moves[0..n], st.root_moves[0..n]);
        @memcpy(r.scores[0..n], st.root_scores[0..n]);
        slot.status.store(2, .release);
        _ = t.deepest.fetchMax(d, .release);
    }
    fn matchesGroup(t: *const Team, id: u8, st: *const rs.RootState) bool {
        if (id >= t.group_count) return false;
        const n: usize = @intCast(st.legal_count.*);
        const expected = (t.root_count - 1 - id) / t.group_count + 1;
        if (n != expected) return false;
        for (0..expected) |j| {
            const move = t.original[id + j*t.group_count];
            for (st.root_moves[0..n]) |m| {
                if (std.mem.eql(u8, m[0..3], move[0..3])) break;
            } else return false;
        }
        return true;
    }
    pub fn publishUpper(t: *Team, id: u8, st: *const rs.RootState, upper: i16) void {
        if (!covered(st) or !t.matchesGroup(id, st)) return;
        for (st.root_moves[0..@intCast(st.legal_count.*)]) |m| if (m[2] == 3) return;
        const d: usize = @intCast(st.depth.*);
        _ = t.groups[d][id].upper.fetchMin(upper, .release);
        t.combine(d);
    }
    pub fn publishGroup(t: *Team, id: u8, st: *const rs.RootState, score: i16, lo: i16, hi: i16, sel_ply: i16) void {
        if (!complete(st, score, lo) or score >= hi or !t.matchesGroup(id, st)) return;
        const d: usize = @intCast(st.depth.*);
        const g = &t.groups[d][id];
        if (g.ready.load(.monotonic)) return;
        g.score = score;
        g.best = st.best_move.*;
        g.captured = st.best_captured.*;
        g.check = st.best_check.*;
        g.state_7242 = st.state_7242.*;
        g.reached = st.depth_reached.*;
        g.sel_ply = sel_ply;
        g.len = @intCast(st.pv_length.*);
        @memcpy(g.pv[0..g.len], st.pv[0..g.len]);
        g.ready.store(true, .release);
        _ = t.best_score[d].fetchMax(score, .release);
        _ = t.group_completions[d].fetchAdd(1, .release);
        t.combine(d);
    }
    fn combine(t: *Team, d: usize) void {
        const slot = &t.slots[d];
        if (slot.status.load(.monotonic) != 0) return;
        var exact: [31]?*const Group = @splat(null);
        var strongest: ?*const Group = null;
        var largest_upper: i16 = -32768;
        var sel_ply: i16 = 0;
        for (t.groups[d][0..t.group_count], 0..) |*g, i| {
            if (g.ready.load(.acquire)) {
                exact[i] = g;
                if (strongest == null or g.score > strongest.?.score) strongest = g;
                sel_ply = @max(sel_ply, g.sel_ply);
            } else {
                const upper = g.upper.load(.acquire);
                if (upper == 32767) return;
                largest_upper = @max(largest_upper, upper);
            }
        }
        const winner = strongest orelse return;
        if (winner.score < largest_upper) return;
        if (slot.status.cmpxchgStrong(0, 1, .monotonic, .monotonic) != null) return;
        const r = &slot.result;
        r.sel_ply = sel_ply;
        r.count = @intCast(t.root_count);
        r.score = winner.score;
        r.best = winner.best;
        r.captured = winner.captured;
        r.check = winner.check;
        r.reached = winner.reached;
        r.state_7242 = winner.state_7242;
        r.len = @intCast(winner.len);
        @memcpy(r.pv[0..winner.len], winner.pv[0..winner.len]);
        for (t.original[0..t.root_count], 0..) |m, i| {
            const p = exact[i % t.group_count];
            r.moves[i] = m;
            r.scores[i] = if (p != null and std.mem.eql(u8, m[0..3], p.?.best[0..3])) p.?.score else -20000;
        }
        slot.status.store(2, .release);
        _ = t.deepest.fetchMax(@intCast(d), .release);
    }
};

pub fn nextDepth(current: i8, next: i8, limit: i16, frontier: i8, lane: u8) i8 {
    if (next < 4 or next <= current) return next;
    var wanted = @max(next, frontier + 1);
    if (@as(u8, @intCast(wanted)) % 2 != lane % 2) wanted += 1;
    // Fixed-depth commands still get a search of their requested final depth.
    const last: i8 = @intCast(std.math.clamp(limit - 1, 1, 35));
    return @max(next, @min(last, wanted));
}

test "full-root helpers respect the final depth and never rewind" {
    for (1..32) |n| for (2..32) |limit| for (1..limit) |d| {
        const next: i8 = @intCast(d + 1);
        const result = nextDepth(@intCast(d), next, @intCast(limit), 16, @intCast(n));
        try std.testing.expect(result >= next and result <= @max(limit - 1, d + 1));
    };
}

test "only a complete exact result over the original legal move set can advance the team" {
    var t: Team = .{};
    var moves: [rs.max_root_moves][4]u8 = undefined;
    moves[0] = .{ 21, 31, 0, 0 };
    moves[1] = .{ 22, 32, 5, 0 };
    t.initMoves(moves[0..2]);
    var depth: i8 = 8;
    var level: u8 = 3;
    var stop: u8 = 1;
    var zero: u8 = 0;
    var zero16: u16 = 0;
    var exclude: i16 = 0;
    var ceiling: i16 = 35;
    var legal: i8 = 2;
    var count: u8 = 2;
    var len: i8 = 1;
    var pv: [37]u16 = @splat(0);
    pv[0] = 21 | (31 << 8);
    var best = moves[0];
    var state: [6]u8 = @splat(0);
    var scores: [rs.max_root_moves]i16 = @splat(0);
    const st: rs.RootState = .{ .depth = &depth, .level = &level, .stop = &stop, .search_over = &zero,
        .excluded_count = &exclude, .mate_mode = &zero16, .random_off = &zero16, .random_limit = &zero16,
        .ply_ceiling = &ceiling, .default_ceiling = &ceiling,
        .legal_count = &legal, .root_move_number = &count, .pv_length = &len, .pv = &pv,
        .best_move = &best, .root_moves = &moves, .best_captured = &zero, .best_check = &zero,
        .depth_reached = &count, .state_7242 = &state, .root_scores = &scores };
    t.publish(&st, 12, 0, 100, 20);
    try std.testing.expect(t.bestAtLeast(1) == null);
    stop = 0;
    t.publish(&st, 0, 0, 100, 20);
    t.publish(&st, 100, 0, 100, 20);
    count = 1;
    t.publish(&st, 12, 0, 100, 20);
    count = 2;
    moves[1][2] = 2;
    t.publish(&st, 12, 0, 100, 20);
    try std.testing.expect(t.bestAtLeast(1) == null);
    moves[1][2] = 5;
    t.publish(&st, 12, 0, 100, 20);
    try std.testing.expectEqual(12, t.bestAtLeast(8).?.result.score);
    try std.testing.expect(t.bestAtLeast(9) == null);
    depth = 10;
    t.publish(&st, 17, 0, 100, 24);
    try std.testing.expectEqual(10, t.bestAtLeast(9).?.d);
    try std.testing.expectEqual(17, t.bestAtLeast(9).?.result.score);

    var split: Team = .{};
    split.initMoves(moves[0..2]);
    split.group_count = 2;
    const other = moves[1];
    legal = 1;
    count = 1;
    split.publishGroup(1, &st, 13, 0, 100, 20); // wrong move for this group
    split.publishGroup(0, &st, 15, 0, 100, 20);
    split.publishGroup(0, &st, 25, 0, 100, 20); // repeated result cannot fill a different group
    try std.testing.expect(split.bestAtLeast(1) == null);
    try std.testing.expectEqual(15, split.groupFor(10, moves[0]).?.score);
    best = other;
    pv[0] = @as(u16, best[0]) | (@as(u16, best[1]) << 8);
    moves[0] = other;
    stop = 1;
    split.publishGroup(1, &st, 30, 0, 100, 24);
    try std.testing.expect(split.bestAtLeast(1) == null);
    stop = 0;
    split.publishGroup(1, &st, 30, 0, 100, 24);
    const merged = split.bestAtLeast(10).?.result;
    try std.testing.expectEqual(2, merged.count);
    try std.testing.expectEqual(30, merged.score);
    try std.testing.expectEqual(other, merged.best);
    try std.testing.expectEqual(pv[0], merged.pv[0]);

    var bounded: Team = .{};
    bounded.initMoves(t.original[0..2]);
    bounded.group_count = 2;
    bounded.publishUpper(1, &st, 20);
    try std.testing.expect(bounded.bestAtLeast(1) == null);
    best = t.original[0];
    moves[0] = best;
    pv[0] = @as(u16, best[0]) | (@as(u16, best[1]) << 8);
    bounded.publishGroup(0, &st, 15, 0, 100, 24);
    try std.testing.expect(bounded.bestAtLeast(1) == null); // the other group could still beat 15
    moves[0] = other;
    bounded.publishUpper(1, &st, 14);
    try std.testing.expectEqual(15, bounded.bestAtLeast(10).?.result.score);
    try std.testing.expectEqual(best, bounded.bestAtLeast(10).?.result.best);
}
