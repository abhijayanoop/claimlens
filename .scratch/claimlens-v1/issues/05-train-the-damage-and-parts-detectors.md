# 05: Train the damage and parts detectors

**Spec:** `.scratch/claimlens-v1/spec.md`

**What to build:** Two RT-DETRv2-R18 detectors, one for damage and one for car parts, trained by one script on the local GPU, each with a measured mAP. Time-boxed: hard stop on January 2.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Uses the MIT-licensed Car Parts and Damages dataset, with labels identified by class name because its two folders are swapped
- [ ] Polygons are converted to boxes, and invalid boxes are dropped and counted
- [ ] Data is split 70/15/15, with near-duplicate shots of one car kept in the same split
- [ ] Checkpoints are chosen on validation; the test split is used only for final numbers
- [ ] Trains at 640x640 with batch size 8 (measured: 19.1 images/s, 3.8 GB)
- [ ] Reports mAP@50 and mAP@50-95 per detector and per class
- [ ] The run can be repeated from a fixed seed and one command
- [ ] If results are poor at the hard stop, ship them and report the real numbers
