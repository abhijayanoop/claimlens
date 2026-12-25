# 05: Train the damage and parts detectors

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Two RT-DETRv2-R18 detectors, one for damage and one for car parts, trained by one script on the local GPU, each with a measured mAP. Time-boxed: hard stop on January 2.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Uses the MIT-licensed Car Parts and Damages dataset, with labels identified by class name because its two folders are swapped
- [x] Polygons are converted to boxes, and invalid boxes are dropped and counted
- [x] Data is split 70/15/15, with near-duplicate shots of one car kept in the same split
- [x] Checkpoints are chosen on validation; the test split is used only for final numbers
- [x] Trains at 640x640 with batch size 8 (measured: 19.1 images/s, 3.8 GB)
- [x] Reports mAP@50 and mAP@50-95 per detector and per class
- [x] The run can be repeated from a fixed seed and one command
- [x] If results are poor at the hard stop, ship them and report the real numbers


## Comments

- Test scores (mAP@50 / mAP@50-95): damage 0.128 / 0.069, parts 0.898 / 0.691. Per class in `training/results/`.
- For tickets 06 and 07: "found without damage" from the damage detector is weak evidence, since it misses most small damage. Weights are in `weights/damage` and `weights/parts`, only on the training laptop.
- For ticket 12: take evaluation photos from the `test` list in `training/results/split.json`.
- Shots are grouped by DINOv2 similarity of 0.86 or more, chosen by eye. One car seen from very different angles can still cross splits.
