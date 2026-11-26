const std = @import("std");

/// The caller passes only the sorted legal prefix from root preparation.
/// Each helper works ahead on a different group. The principal still
/// compares every move with MChess's normal aspiration and re-search rules.
pub fn assign(moves: [][4]u8, scores: []i16, helper: usize, helpers: usize) usize {
    std.debug.assert(moves.len == scores.len and helper < helpers);
    if (moves.len == 0) return 0;
    if (helper >= moves.len) {
        const offset = helper % moves.len;
        std.mem.rotate([4]u8, moves, offset);
        std.mem.rotate(i16, scores, offset);
        return moves.len;
    }
    var dst: usize = 0;
    var src = helper;
    while (src < moves.len) : (src += helpers) {
        moves[dst] = moves[src];
        scores[dst] = scores[src];
        dst += 1;
    }
    return dst;
}

test "helpers cover legal moves with associated scores and leave rejected moves outside the list" {
    for (1..33) |n| {
        for (1..32) |helpers| {
            var covered: [32]usize = @splat(0);
            for (0..helpers) |helper| {
                var moves: [33][4]u8 = undefined;
                var scores: [33]i16 = undefined;
                for (0..33) |i| {
                    moves[i] = .{ @intCast(i), 20, 0, 0 };
                    scores[i] = @intCast(1000 - i);
                }
                const count = assign(moves[0..n], scores[0..n], helper, helpers);
                try std.testing.expect(count > 0);
                for (moves[0..count], scores[0..count]) |m, score| {
                    try std.testing.expect(m[0] < n);
                    try std.testing.expectEqual(@as(i16, 1000) - m[0], score);
                    if (helper < n) covered[m[0]] += 1;
                }
                try std.testing.expectEqual(@as(u8, @intCast(n)), moves[n][0]);
            }
            for (covered[0..n]) |hits| try std.testing.expectEqual(@as(usize, 1), hits);
        }
    }
}
