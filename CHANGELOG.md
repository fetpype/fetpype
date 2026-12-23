# Changelog

All notable changes to fetpype are documented here. Releases follow [semantic versioning](https://semver.org/): see the [contributing guide](https://fetpype.github.io/fetpype/contributing/#updating-the-changelog) for how to update it.

## [Unreleased]

## [2.1.2] - 2026-12-23

### Changed
- update doc on output data with new datasink rules for preprocessing files
- clarify singularity instructions in the home page of the doc

## [2.1.1] - 2026-12-17

### Added
- add `fetpype_run_surf` workflow to the documentation.

### Changed
- rec and seg labels are now set based on input filenames in `fetpype_run_surf` and `fetpype_run_seg` (only rec label) workflows.
- changed the default brain extraction method for singularity in the documentation.

### Fixed
- fix `fetpype_run_surf` workflow with right connections for output nodes.
- fix checks on the reconstruction or segmentation methods in `fetpype_run_surf` and `fetpype_run_seg` workflows (inside the `if not ignore_checks` condition).
- remove useless folder creation.

## [2.1.0] - 2026-12-16

### Added
- save all the preprocessing files with the `--save-intermediates` flag in the `pipeline_fet` workflow (brain mask, dilated brain mask, cropped images, bias corrected images).
- add test for regex substitution rules for preprocessing filenames and surface reconstruction filenames.

### Changed
- add function in regex substitution rules to handle the four cases with/without session/acquisition.
- remove the condition on `rec_label` to activate the rule 4 (for segmentation) even if there is no reconstruction label in the 3D T2 filenames.

### Fixed
- fix regex substitution rules for preprocessing filenames (denoised images and cropped masks).

### Removed
- remove the Rule 4.6 (for multi-BOUNTI segmentation) from regex substitution rules because it is now included in the Rule 4 that handle all the segmentation methods.

## [2.0.0] - 2026-10-08

### Added
- **Breaking:** Added a new brain mask dilation step brain extraction, and this is enabled by default. This changes input for reconstruction, and therefore the downstream results. Dilated masks are saved as `*_dilated_mask*`. Custom preprocessing configs must now include a `mask_dilation` section. A user should set `mask_dilation.enabled: false` to keep the behaviour like the previous versions of `fetpype`.
- Added an automated release control.

### Added
- Support for the BIDS `acq-` (acquisition) entity in input file names.
- Documentation for running fetpype with Singularity, including notes for mesocentre users.

## [1.1.0] - 2026-07-24

### Added
- Bias field correction and intensity clipping as post-processing options.
- FetalSynthSeg as an alternative segmentation method to BOUNTI.

## [1.0.1] - 2026-05-19

Post-JOSS review release.

### Added
- The JOSS paper in the repository.
- A small toy dataset in `test_data` to help users try fetpype out.

### Changed
- Added a tutorial, substantially revised the documentation, and clarified system dependencies.
- `pytest` is now a dev dependency.

### Fixed
- Indexing failing after the `nipype_dir` was created inside the `data_dir`.
- `--masks` in `fetpype_run` leading to errors due to wrong workflow connections.

## [1.0.0] - 2025-10-09

First full release of fetpype, featuring the full processing pipeline.
