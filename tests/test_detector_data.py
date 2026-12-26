import numpy as np
import pytest
from dataset import (
    Box,
    damaged_parts,
    group_near_duplicates,
    label_set,
    score,
    split_groups,
    to_boxes,
)


def polygon(name: str, *points: tuple[float, float]) -> dict[str, object]:
    return {"classTitle": name, "points": {"exterior": [list(p) for p in points], "interior": []}}


def test_a_polygon_becomes_the_box_around_it_clipped_to_the_photo() -> None:
    dent = polygon("Dent", (10, 20), (50, 25), (30, 90))
    over_the_edge = polygon("Scratch", (-5, 10), (120, 10), (120, 40))

    boxes, dropped = to_boxes([dent, over_the_edge], width=100, height=100)

    assert boxes == [Box("Dent", 10, 20, 40, 70), Box("Scratch", 0, 10, 100, 30)]
    assert dropped == 0


def test_boxes_with_no_area_are_dropped_and_counted() -> None:
    flat = polygon("Dent", (10, 20), (50, 20), (30, 20))
    outside = polygon("Dent", (200, 200), (210, 200), (210, 210))
    no_points = polygon("Dent")

    assert to_boxes([flat, outside, no_points], width=100, height=100) == ([], 3)


def test_a_folder_is_identified_by_its_class_names_not_its_own_name() -> None:
    assert label_set({"Dent", "Scratch"}) == "damage"
    assert label_set({"Hood", "Front-bumper"}) == "parts"
    with pytest.raises(ValueError):
        label_set({"Cat"})


def test_near_duplicate_shots_are_grouped_even_through_a_middle_shot() -> None:
    # a~b and b~c are alike enough, a~c is not; d is alone.
    embeddings = np.array([[1.0, 0, 0], [0.8, 0.6, 0], [0.28, 0.96, 0], [0, 0, 1.0]])

    groups = group_near_duplicates(["a", "b", "c", "d"], embeddings, threshold=0.75)

    assert groups == [["a", "b", "c"], ["d"]]


def test_the_split_is_70_15_15_keeps_groups_whole_and_repeats_from_its_seed() -> None:
    groups = [[f"{n}-a", f"{n}-b"] for n in range(50)] + [[f"{n}"] for n in range(100)]

    splits = split_groups(groups, seed=0)

    assert {name: len(keys) for name, keys in splits.items()} == {
        "train": 140,
        "val": 30,
        "test": 30,
    }
    for group in groups:
        assert sum(set(group) <= set(keys) for keys in splits.values()) == 1
    assert splits == split_groups(groups, seed=0)
    assert splits != split_groups(groups, seed=1)


def test_map_is_reported_at_50_and_50_to_95_overall_and_per_class() -> None:
    truth = [[Box("Dent", 10, 10, 100, 100), Box("Scratch", 200, 200, 100, 100)]]
    # The dent is exact. The scratch overlaps its box by 0.6, so it counts at 0.50 and 0.55 only.
    found = [[(Box("Dent", 10, 10, 100, 100), 0.9), (Box("Scratch", 200, 200, 100, 60), 0.8)]]

    scores = score(truth, found, ["Dent", "Scratch"])

    assert scores["per_class"]["Dent"] == {"map50": 1.0, "map50_95": 1.0}
    assert scores["per_class"]["Scratch"] == {"map50": 1.0, "map50_95": pytest.approx(0.3)}
    assert scores["map50"] == 1.0
    assert scores["map50_95"] == pytest.approx(0.65)
    assert score(truth, [[]], ["Dent", "Scratch"])["map50_95"] == 0.0


def test_damaged_parts_are_counted_by_which_part_each_damage_box_mostly_lies_on() -> None:
    door, hood = Box("Front-door", 0, 0, 100, 100), Box("Hood", 200, 0, 100, 100)
    wheel = Box("Front-wheel", 400, 0, 100, 100)
    truth = [[Box("Dent", 10, 10, 20, 20), Box("Scratch", 210, 10, 20, 20)]]
    # The door is caught. The hood is missed: its only box is under the cut-off. The wheel is a
    # false alarm. The last box lies mostly outside the door, so it marks nothing.
    found = [
        [
            (Box("Damage", 15, 15, 20, 20), 0.9),
            (Box("Damage", 210, 10, 20, 20), 0.2),
            (Box("Damage", 410, 10, 20, 20), 0.8),
            (Box("Damage", 90, 90, 100, 100), 0.7),
        ]
    ]

    counted = damaged_parts([[door, hood, wheel]], truth, found, cutoff=0.5)

    assert counted == {"caught": 1, "missed": 1, "false_alarms": 1}
