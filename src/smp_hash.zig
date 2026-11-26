//! Native, shared MChess transposition storage. Keep the node's original move,
//! score, depth and bound format. Validate all 48 key bits and the side to move.
const std = @import("std");
const cpu = @import("builtin").cpu;
const wide = cpu.arch == .x86_64 and std.Target.x86.featureSetHas(cpu.features, .cx16);
// The stamp contains the generation, one occupied bit and a five-bit writer ID.
// On supported x86-64 targets a shared slot is read and replaced atomically
// as one 16-byte value. Other targets lock the payload after checking its
// atomic stamp. A new generation starts only after all workers join.
const Slot = extern struct { entry: [10]u8 align(16), upper: u16, stamp: u32 };
fn loadWide(p: *const Slot) Slot {
    const word = @atomicLoad(u128, @as(*const u128, @ptrCast(p)), .monotonic);
    return std.mem.bytesToValue(Slot, std.mem.asBytes(&word));
}
comptime {
    std.debug.assert(@sizeOf(Slot) == 16);
}

pub const Table = struct {
    slots: []Slot,
    generation: u32 = 1,
    // Only changed between searches, after the last worker joins.
    shared: bool = true,
    locks: [4096]std.atomic.Mutex = @splat(.unlocked),

    pub fn init(gpa: std.mem.Allocator, mb: u32) !*Table {
        const t = try gpa.create(Table);
        errdefer gpa.destroy(t);
        const slots = try gpa.alloc(Slot, @as(usize, mb) * 1024 * 1024 / @sizeOf(Slot));
        @memset(std.mem.sliceAsBytes(slots), 0);
        t.* = .{ .slots = slots };
        return t;
    }
    pub fn deinit(t: *Table, gpa: std.mem.Allocator) void {
        gpa.free(t.slots);
        gpa.destroy(t);
    }
    // Workers have all joined when advance() runs; no O(Hash) clearing per move.
    pub fn advance(t: *Table) void {
        t.generation +%= 1;
        if (t.generation > 0x03ffffff) {
            @memset(std.mem.sliceAsBytes(t.slots), 0);
            t.generation = 1;
        }
    }
    pub inline fn index(t: *const Table, side: u1, key: u48) usize {
        const per_side = t.slots.len / 2;
        // Multiply-high range reduction reaches every slot, including for odd MB sizes.
        const high: u32 = @truncate(key >> 16);
        return @as(usize, side) * per_side + @as(usize, @intCast((@as(u64, high) * per_side) >> 32));
    }
    fn lockSlot(t: *Table, i: usize) *std.atomic.Mutex {
        const m = &t.locks[(i ^ (i >> 12)) & (t.locks.len - 1)];
        while (!m.tryLock()) std.atomic.spinLoopHint();
        return m;
    }
    pub fn probe(t: *Table, side: u1, key: u48, worker: u8, out: *[10]u8) bool {
        const i = t.index(side, key);
        const slot = &t.slots[i];
        if (wide and t.shared) {
            const snap = loadWide(slot);
            const hit = snap.stamp >> 6 == t.generation and snap.upper == @as(u16, @truncate(key >> 32)) and
                std.mem.readInt(u32, snap.entry[2..6], .little) == @as(u32, @truncate(key));
            out.* = if (hit) snap.entry else @splat(0);
            return hit and (snap.stamp & 31) != worker;
        }
        // Stale slots are misses. Their payload is never inspected unlocked.
        if (@atomicLoad(u32, &slot.stamp, .monotonic) >> 6 != t.generation) {
            out.* = @splat(0);
            return false;
        }
        const lock = if (t.shared) t.lockSlot(i) else null;
        defer if (lock) |m| m.unlock();
        const stamp = @atomicLoad(u32, &slot.stamp, .monotonic);
        const hit = stamp >> 6 == t.generation and slot.upper == @as(u16, @truncate(key >> 32)) and
            std.mem.readInt(u32, slot.entry[2..6], .little) == @as(u32, @truncate(key));
        out.* = if (hit) slot.entry else @splat(0);
        return hit and (stamp & 31) != worker;
    }
    pub fn store(t: *Table, side: u1, key: u48, worker: u8, entry: *const [10]u8) usize {
        const i = t.index(side, key);
        const occupied: u32 = @intFromBool(entry[8] & 0xc0 != 0);
        const stamp = t.generation << 6 | occupied << 5 | worker;
        if (wide and t.shared) {
            const ptr: *u128 = @ptrCast(&t.slots[i]);
            const item: Slot = .{ .entry = entry.*, .upper = @truncate(key >> 32), .stamp = stamp };
            var previous = @atomicLoad(u128, ptr, .monotonic);
            while (true) {
                const old = std.mem.bytesToValue(Slot, std.mem.asBytes(&previous));
                if (old.stamp >> 5 == (t.generation << 1 | 1) and occupied == 1 and old.upper == item.upper and
                    std.mem.eql(u8, old.entry[2..6], entry[2..6])) {
                    const was = old.entry[8] & 63;
                    const next = entry[8] & 63;
                    if (was <= 35 and next <= 35 and (was > next or
                        (was == next and old.entry[8] & 0xc0 == 0x40 and entry[8] & 0xc0 != 0x40))) return i;
                }
                const word = std.mem.bytesToValue(u128, std.mem.asBytes(&item));
                previous = @cmpxchgWeak(u128, ptr, previous, word, .monotonic, .monotonic) orelse return i;
            }
        }
        const lock = if (t.shared) t.lockSlot(i) else null;
        defer if (lock) |m| m.unlock();
        const slot = &t.slots[i];
        slot.entry = entry.*;
        slot.upper = @truncate(key >> 32);
        @atomicStore(u32, &slot.stamp, stamp, .monotonic);
        return i;
    }
    pub fn hashfull(t: *Table) u32 {
        var used: u32 = 0;
        for (0..1000) |n| {
            const i: usize = @intCast(@as(u64, n) * t.slots.len / 1000);
            const stamp = if (wide and t.shared) blk: {
                const slot = loadWide(&t.slots[i]);
                break :blk slot.stamp;
            } else @atomicLoad(u32, &t.slots[i].stamp, .monotonic);
            used += @intFromBool(stamp >> 5 == (t.generation << 1 | 1));
        }
        return used;
    }
};

test "MChess slots validate full key, color, generation and worker identity" {
    const t = try Table.init(std.testing.allocator, 3);
    defer t.deinit(std.testing.allocator);
    const key: u48 = 0xfffffffffffe;
    var entry: [10]u8 = @splat(0);
    std.mem.writeInt(u32, entry[2..6], @truncate(key), .little);
    entry[8] = 0xc9;
    var got: [10]u8 = undefined;
    try std.testing.expectEqual(t.slots.len - 1, t.store(1, key, 31, &entry));
    try std.testing.expect(t.probe(1, key, 0, &got));
    try std.testing.expectEqual(entry, got);
    try std.testing.expect(!t.probe(1, key, 31, &got));
    try std.testing.expectEqual(entry, got);
    try std.testing.expect(!t.probe(1, key ^ 1, 0, &got));
    try std.testing.expectEqual(@as([10]u8, @splat(0)), got);
    try std.testing.expect(!t.probe(0, key, 0, &got));
    try std.testing.expectEqual(@as([10]u8, @splat(0)), got);
    t.advance();
    try std.testing.expect(!t.probe(1, key, 0, &got));
    try std.testing.expectEqual(@as([10]u8, @splat(0)), got);
}

test "hashfull follows the bound and generation in either thread mode" {
    const t = try Table.init(std.testing.allocator, 1);
    defer t.deinit(std.testing.allocator);
    var entry: [10]u8 = @splat(0);
    for ([_]bool{ false, true }) |shared| {
        t.shared = shared;
        entry[8] = 0x40;
        _ = t.store(0, 0, 31, &entry);
        try std.testing.expectEqual(1, t.hashfull());
        entry[8] = 0;
        _ = t.store(0, 0, 0, &entry);
        try std.testing.expectEqual(0, t.hashfull());
        t.generation = 0x03ffffff;
        entry[8] = 0x80;
        _ = t.store(0, 0, 0, &entry);
        t.advance();
        try std.testing.expectEqual(1, t.generation);
        try std.testing.expectEqual(0, t.hashfull());
    }
}

test "a late shallow writer cannot evict a deeper same-position result on the wide shared path" {
    if (!wide) return error.SkipZigTest;
    const t = try Table.init(std.testing.allocator, 1);
    defer t.deinit(std.testing.allocator);
    var e: [10]u8 = @splat(0);
    e[8] = 0x48;
    _ = t.store(1, 0, 0, &e);
    e[8] = 0xc5;
    _ = t.store(1, 0, 3, &e);
    var got: [10]u8 = undefined;
    try std.testing.expect(t.probe(1, 0, 3, &got));
    try std.testing.expectEqual(0x48, got[8]);
    e[8] = 0xc8;
    _ = t.store(1, 0, 3, &e);
    try std.testing.expect(t.probe(1, 0, 3, &got));
    try std.testing.expectEqual(0x48, got[8]);
    t.advance();
    _ = t.store(1, 0, 3, &e);
    try std.testing.expect(t.probe(1, 0, 0, &got));
    try std.testing.expectEqual(0xc8, got[8]);
}

test "contending workers never accept mixed keys or torn payloads" {
    const Worker = struct {
        fn run(t: *Table, id: u8, failed: *std.atomic.Value(bool)) void {
            const key: u48 = id; // Same slot for all four keys.
            for (0..30000) |i| {
                var entry: [10]u8 = @splat(0);
                entry[0] = @truncate(i);
                entry[1] = ~entry[0];
                std.mem.writeInt(u32, entry[2..6], id, .little);
                entry[6] = id;
                entry[7] = ~id;
                entry[8] = 0x41;
                entry[9] = id ^ entry[0];
                _ = t.store(0, key, id, &entry);
                const query: u8 = @truncate((i + id) % 4);
                var got: [10]u8 = undefined;
                const peer = t.probe(0, query, id, &got);
                if (got[8] == 0) continue;
                if (std.mem.readInt(u32, got[2..6], .little) != query or got[6] != query or
                    got[7] != ~query or got[0] != ~got[1] or got[9] != query ^ got[0] or
                    peer != (id != query)) failed.store(true, .monotonic);
            }
        }
    };
    const t = try Table.init(std.testing.allocator, 1);
    defer t.deinit(std.testing.allocator);
    var failed = std.atomic.Value(bool).init(false);
    {
        var jobs: [4]std.Thread = undefined;
        var launched: usize = 0;
        defer for (jobs[0..launched]) |job| job.join();
        for (&jobs, 0..) |*job, worker| {
            job.* = try std.Thread.spawn(.{}, Worker.run, .{ t, @as(u8, @intCast(worker)), &failed });
            launched += 1;
        }
    }
    try std.testing.expect(!failed.load(.monotonic));
}
