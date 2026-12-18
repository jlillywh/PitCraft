import math

import pytest

from mine.roads import RoadNetwork
from mine.route import Route


def test_two_roads_sharing_end_join_into_one_network():
    net = RoadNetwork(snap_m=15.0)
    r1 = net.add_road([(0, 0), (100, 0)])
    r2 = net.add_road([(100, 0), (100, 80)])

    assert r1 != r2
    # Shared end point must reuse the existing node (3 nodes total, not 4)
    assert len(net.nodes) == 3

    route = net.shortest_path((0, 0), (100, 80))
    assert isinstance(route, Route)
    assert route.start == pytest.approx((0.0, 0.0))
    assert route.end == pytest.approx((100.0, 80.0))
    assert route.length == pytest.approx(180.0)


def test_road_snaps_to_intermediate_vertex():
    net = RoadNetwork(snap_m=15.0)
    net.add_road([(0, 0), (50, 0), (100, 0)])
    # Branch starts 10 m from the midpoint vertex (50, 0) -> snaps to (50, 0)
    net.add_road([(50, 10), (50, 80)])

    assert len(net.nodes) == 4
    route = net.shortest_path((0, 0), (50, 80))
    assert route is not None
    assert route.length == pytest.approx(50.0 + 80.0)


def test_path_length_equals_hand_summed_segments():
    net = RoadNetwork(snap_m=15.0)
    net.add_road([(0, 0), (30, 40), (90, 40)])
    net.add_road([(90, 40), (120, 80)])

    expected = math.hypot(30, 40) + 60.0 + math.hypot(30, 40)  # 50 + 60 + 50 = 160
    fwd = net.shortest_path((0, 0), (120, 80))
    rev = net.shortest_path((120, 80), (0, 0))

    assert fwd is not None and rev is not None
    assert fwd.length == pytest.approx(expected)
    assert rev.length == pytest.approx(expected)


def test_shorter_of_two_alternative_paths_is_chosen():
    net = RoadNetwork(snap_m=15.0)
    # Long path: (0,0) -> (50,100) -> (100,0)
    net.add_road([(0, 0), (50, 100), (100, 0)])
    # Shorter path: (0,0) -> (50,20) -> (100,0)
    net.add_road([(0, 0), (50, 20), (100, 0)])

    route = net.shortest_path((0, 0), (100, 0))
    assert route is not None
    expected_short = 2.0 * math.hypot(50, 20)
    assert route.length == pytest.approx(expected_short)
    # Verify the midpoint of the chosen route is (50, 20), not (50, 100)
    assert tuple(route.points[1]) == pytest.approx((50.0, 20.0))


def test_unconnected_points_return_none():
    net = RoadNetwork(snap_m=15.0)
    net.add_road([(0, 0), (50, 0)])
    net.add_road([(200, 0), (250, 0)])

    # Disconnected components (by coordinates and by node id)
    assert net.shortest_path((0, 0), (250, 0)) is None
    n0 = net.nearest_node(0, 0, 1.0)
    n3 = net.nearest_node(250, 0, 1.0)
    assert n0 is not None and n3 is not None
    assert net.shortest_path(n0, n3) is None

    # Point far from any node
    assert net.shortest_path((0, 0), (50, 100)) is None
    # Unknown node id
    assert net.shortest_path(n0, 999) is None


def test_snapping_only_within_snap_m():
    # Distance 15.0 <= snap_m (15.0) -> snaps and joins
    net_snap = RoadNetwork(snap_m=15.0)
    net_snap.add_road([(0, 0), (100, 0)])
    net_snap.add_road([(115, 0), (200, 0)])
    assert len(net_snap.nodes) == 3
    route = net_snap.shortest_path((0, 0), (200, 0))
    assert route is not None
    assert route.length == pytest.approx(200.0)

    # Distance 15.1 > snap_m (15.0) -> does NOT snap; two disconnected roads
    net_nosnap = RoadNetwork(snap_m=15.0)
    net_nosnap.add_road([(0, 0), (100, 0)])
    net_nosnap.add_road([(115.1, 0), (200, 0)])
    assert len(net_nosnap.nodes) == 4
    assert net_nosnap.shortest_path((0, 0), (200, 0)) is None


def test_nearest_node():
    net = RoadNetwork(snap_m=15.0)
    assert net.nearest_node(0, 0, 15.0) is None

    net.add_road([(0, 0), (100, 0)])
    n_start = net.nearest_node(3, 4, 5.0)  # distance == 5.0
    assert n_start is not None
    assert net.nodes[n_start] == pytest.approx((0.0, 0.0))

    assert net.nearest_node(3, 4, 4.99) is None

    n_end = net.nearest_node(98, 1, 10.0)
    assert n_end is not None
    assert net.nodes[n_end] == pytest.approx((100.0, 0.0))


def test_shortest_path_by_node_ids_and_same_node():
    net = RoadNetwork(snap_m=15.0)
    net.add_road([(0, 0), (60, 0), (60, 80)])
    a = net.nearest_node(0, 0, 1.0)
    b = net.nearest_node(60, 80, 1.0)

    route = net.shortest_path(a, b)
    assert route is not None
    assert route.length == pytest.approx(140.0)

    zero = net.shortest_path(a, a)
    assert isinstance(zero, Route)
    assert zero.length == pytest.approx(0.0)


def test_short_road_does_not_collapse_and_validation():
    net = RoadNetwork(snap_m=15.0)
    net.add_road([(0, 0), (10, 0)])
    assert len(net.nodes) == 2
    route = net.shortest_path((0, 0), (10, 0))
    assert route is not None
    assert route.length == pytest.approx(10.0)

    with pytest.raises(ValueError):
        net.add_road([(0, 0)])


def test_to_list_and_from_config(cfg):
    assert cfg["roads"]["snap_m"] == 15.0
    net = RoadNetwork.from_config(cfg)
    assert net.snap_m == 15.0
    assert net.to_list() == []

    net.add_road([(0, 0), (50, 0)])
    net.add_road([(55, 0), (100, 20)])  # snaps to (50, 0)
    assert net.to_list() == [
        [[0.0, 0.0], [50.0, 0.0]],
        [[50.0, 0.0], [100.0, 20.0]],
    ]
