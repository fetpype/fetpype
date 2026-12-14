import os
import json
import nipype.pipeline.engine as pe
from fetpype.pipelines.full_pipeline import (
    create_surf_pipeline,
)
from fetpype.utils.utils_bids import (
    create_datasource,
    create_bids_datasink,
    create_description_file,
    get_label_from_files,
)
from fetpype import VALID_SEGMENTATION
from fetpype.workflows.utils import (
    init_and_load_cfg,
    check_and_update_paths,
    get_pipeline_name,
    get_default_parser,
    check_valid_pipeline,
)
from fetpype.utils.logging import setup_logging, status_line

###############################################################################


def create_surf_workflow(
    data_dir,
    out_dir,
    nipype_dir,
    subjects,
    sessions,
    acquisitions,
    cfg_path,
    nprocs,
    ignore_checks=False,
    debug=False,
    verbose=False,
):
    """
    Instantiates and runs the workflow of fetpype's surface
    extraction pipeline.

    Args:
        data_dir (str):
            Path to the BIDS directory that contains anatomical images.
        out_dir (str):
            Path to the output directory (will be created if not already
            existing). Previous outputs may be overriden.
        nipype_dir (str):
            Path to the nipype directory.
        subjects (list[str], optional):
            List of subject IDs matching the BIDS specification
            (e.g., sub-[SUB1], sub-[SUB2], ...).
        sessions (list[str], optional):
            List of session IDs matching the BIDS specification
            (e.g., ses-[SES1], ses-[SES2], ...).
        acquisitions (list[str], optional):
            List of acquisition names matching the BIDS specification
            (e.g., acq-[ACQ1], ...).
        cfg_path (str):
            Path to a hydra  configuration file (YAML) specifying pipeline
            parameters.
        nprocs (int):
            Number of processes to be launched by MultiProc.
        debug (bool):
            Whether to enable debug mode.
        verbose (bool):
            Whether to enable verbose mode.
    """

    cfg = init_and_load_cfg(cfg_path)
    pipeline_name = get_pipeline_name(cfg, only_surf=True)
    data_dir, out_dir, nipype_dir = check_and_update_paths(
        data_dir, out_dir, nipype_dir, pipeline_name
    )

    setup_logging(
        base_dir=nipype_dir,
        debug=debug,
        verbose=verbose,
        capture_prints=True,
    )

    check_valid_pipeline(cfg)
    # if general, pipeline is not in params ,create it and set it to niftymic

    data_desc = os.path.join(data_dir, "dataset_description.json")
    if not ignore_checks:
        if os.path.exists(data_desc):
            with open(data_desc, "r") as f:
                data_desc = json.load(f)
            name = data_desc.get("Name", None)
            name = name.split("_")
            is_valid = False
            for n in name:
                if n.lower() in [s.lower() for s in VALID_SEGMENTATION]:
                    seg_name = n.lower()
                    is_valid = True
                    break
            if not is_valid:
                raise ValueError(
                    f"Method name <{data_desc['Name']}> is not a valid "
                    "segmentation method. Are you sure that you are "
                    "passing a segmented dataset?\n"
                    "If you know what you are doing, you can ignore "
                    "this error by adding --ignore_check to the command line."
                )
        else:
            raise ValueError(
                f"dataset_description.json file not found in {data_dir}. "
                "Please provide a valid BIDS directory."
            )
    # main_workflow
    main_workflow = pe.Workflow(name=pipeline_name)
    main_workflow.base_dir = nipype_dir
    fet_pipe = create_surf_pipeline(cfg)

    output_query = {
        "seg_volume": {
            "datatype": "anat",
            "suffix": "dseg",
            "extension": ["nii", ".nii.gz"],
        }
    }

    # datasource
    datasource = create_datasource(
        output_query,
        data_dir,
        nipype_dir,
        subjects,
        sessions,
        acquisitions,
        save_db=True,
    )

    # in both cases we connect datsource outputs to main pipeline
    main_workflow.connect(
        datasource, "seg_volume", fet_pipe, "inputnode.seg_volume"
    )

    # DataSink

    # Surface data sink:
    pipeline_name = cfg.surface.pipeline
    datasink_path = os.path.join(out_dir, pipeline_name)
    # Create json file to make it BIDS compliant if doesnt exist
    # Eventually, add all parameters to the json file
    os.makedirs(datasink_path, exist_ok=True)

    # Create datasink
    pipeline_name = cfg.surface.pipeline
    os.makedirs(datasink_path, exist_ok=True)
    prev_desc = os.path.join(data_dir, "dataset_description.json")
    if not os.path.exists(prev_desc):
        prev_desc = None
    rec_label = get_label_from_files(data_dir,
                                     label="rec",
                                     suffix="dseg")
    seg_label = get_label_from_files(data_dir,
                                     label="seg",
                                     suffix="dseg")
    if not ignore_checks:
        if not seg_name == seg_label.lower():
            raise ValueError(
                f"Segmentation method <{seg_name}> in the JSON file "
                f"is not the same as the segmentation label <{seg_label} "
                "in the nifti filenames.\n"
                "If you know what you are doing, you can ignore "
                "this error by adding --ignore_check to the command line."
            )

    create_description_file(out_dir, pipeline_name, prev_desc, cfg.surface)
    # Create another datasink for the surface pipeline

    surf_datasink = create_bids_datasink(
        out_dir=out_dir,
        pipeline_name=pipeline_name,
        strip_dir=main_workflow.base_dir,
        name="final_surf_datasink",
        surf_label=cfg.surface.pipeline,
        rec_label=rec_label,
        seg_label=seg_label
    )

    main_workflow.connect(
        fet_pipe, "outputnode.output_surf_lh",
        surf_datasink, f"{pipeline_name}_lh"
    )
    main_workflow.connect(
        fet_pipe, "outputnode.output_surf_rh",
        surf_datasink, f"{pipeline_name}_rh"
    )
    if cfg.save_graph:
        main_workflow.write_graph(
            graph2use="colored",
            format="png",
            simple_form=True,
        )

    main_workflow.run(
        plugin="MultiProc",
        plugin_args={"n_procs": nprocs, "status_callback": status_line},
    )


def main():
    # Command line parser
    parser = get_default_parser("Run the Fetpype surface extraction pipeline.")

    parser.add_argument(
        "--ignore_checks",
        action="store_true",
        help=(
            "Ignore the check to only use data from the list of "
            "validated segmentation methods: "
            f"{', '.join(VALID_SEGMENTATION)}."
        ),
    )
    args = parser.parse_args()

    # main_workflow
    print("Initialising the pipeline...")
    create_surf_workflow(
        data_dir=args.data,
        out_dir=args.out,
        nipype_dir=args.nipype_dir,
        subjects=args.sub,
        sessions=args.ses,
        acquisitions=args.acq,
        cfg_path=args.cfg_path,
        nprocs=args.nprocs,
        ignore_checks=args.ignore_checks,
        debug=args.debug,
        verbose=args.verbose,
    )


if __name__ == "__main__":
    main()
