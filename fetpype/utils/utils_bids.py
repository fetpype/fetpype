import os.path as op

import json
import os
from bids.layout import BIDSLayout, BIDSLayoutIndexer

import nipype.interfaces.io as nio
import nipype.pipeline.engine as pe
from omegaconf import OmegaConf
import re


def create_datasource(
    output_query,
    data_dir,
    nipype_dir,
    subjects=None,
    sessions=None,
    acquisitions=None,
    derivative=None,
    name="bids_datasource",
    extra_derivatives=None,
    save_db=False,
):
    """Create a datasource node that have iterables following BIDS format.
    By default, from a BIDSLayout, lists all the subjects (`<sub>`),
    finds their session numbers (`<ses>`, if any) and their acquisition
    type (`<acq>`, if any), and builds an iterable of tuples
    (sub, ses, acq) with all valid combinations.

    If a list of subjects/sessions/acquisitions is provided, the
    BIDSLayout is not queried and the provided
    subjects/sessions/acquisitions are used as is.

    If derivative is not None, the BIDSLayout will be queried for
    the specified derivative.

    For example, if provided with subjects=["sub01", "sub02"],
    sessions=["01"], acq=["haste", "tru"], the datagrabber will
    attempt at retrieving all of the following combinations:
    ```
    [("sub01", "01", "haste"), ("sub01", "01","tru"),
     ("sub02", "01", "haste"), ("sub02", "01","tru")]
    ```

    Args:
        output_query (dict): A dictionary specifying the output query
            for the BIDSDataGrabber.
        data_dir (str): The base directory of the BIDS dataset.
        subjects (list, optional): List of subject IDs to include.
            If None, all subjects in the dataset are included.
        sessions (list, optional): List of session IDs to include.
            If None, all sessions for each subject are included.
        acquisitions (list, optional): List of acquisition types to include.
            If None, all acquisitions for each subject/session are included.
        derivative (str, optional): The name of the derivative to query.
            If None, no derivative is queried.
        name (str, optional): Name for the datasource node. Defaults to
                            "bids_datasource".
        extra_derivatives (list or str, optional): Additional
            derivatives to include. If provided, these will be
            added to the BIDSDataGrabber.
    Returns:
        pe.Node: A configured BIDSDataGrabber node that retrieves data
        according to the specified parameters.
    """

    bids_datasource = pe.Node(
        interface=nio.BIDSDataGrabber(),
        name=name,
        synchronize=True,
    )

    bids_datasource.inputs.base_dir = data_dir
    if extra_derivatives is not None:
        bids_datasource.inputs.index_derivatives = True
        if isinstance(extra_derivatives, str):
            extra_derivatives = [extra_derivatives]
        bids_datasource.inputs.extra_derivatives = extra_derivatives
    bids_datasource.inputs.output_query = output_query

    # Exclude nipype working dir when it lives inside data_dir: its JSON
    # hash files are lists, not dicts, and crash BIDSLayout metadata indexing.
    ignore = []
    try:
        rel_nipype = os.path.relpath(nipype_dir, data_dir)
        if not rel_nipype.startswith(".."):
            ignore.append(re.compile(re.escape(rel_nipype)))
    except ValueError:
        pass
    layout = BIDSLayout(
        data_dir,
        validate=False,
        indexer=BIDSLayoutIndexer(ignore=ignore),
    )

    # Needed as the layout uses validate which
    # does not work with our segmentation files.

    if save_db:
        layout_db = os.path.join(nipype_dir, "layout_db")
        if os.path.exists(layout_db):
            os.remove(os.path.join(layout_db, "layout_index.sqlite"))
        layout.save(layout_db)

        bids_datasource.inputs.load_layout = layout_db

    # Verbose
    print("BIDS layout:", layout)
    print("\t", layout.get_subjects())
    print("\t", layout.get_sessions())
    iterables = [("subject", "session", "acquisition"), []]

    existing_sub = layout.get_subjects()
    if subjects is None:
        subjects = existing_sub

    for sub in subjects:
        if sub not in existing_sub:
            raise ValueError(
                f"Requested subject {sub} was not found in the "
                f"folder {data_dir}."
            )

        existing_ses = layout.get_sessions(subject=sub)
        if sessions is None:
            sessions_subj = existing_ses
        else:
            sessions_subj = sessions
        # If no sessions are found, it is possible that there is no session.
        sessions_subj = [None] if len(sessions_subj) == 0 else sessions_subj
        for ses in sessions_subj:
            if ses is not None and ses not in existing_ses:
                print(
                    f"WARNING: Session {ses} was not found for subject {sub}."
                )
            existing_acq = layout.get_acquisition(subject=sub, session=ses)
            if acquisitions is None:
                acquisitions_subj = existing_acq
            else:
                acquisitions_subj = acquisitions
            # If there is no acquisition found, maybe the acquisition
            # tag was not specified.
            acquisitions_subj = (
                [None] if len(acquisitions_subj) == 0 else acquisitions_subj
            )
            for acq in acquisitions_subj:
                if acq is not None and acq not in existing_acq:
                    print(
                        f"WARNING: Acquisition {acq} was not found for "
                        f"subject {sub} session {ses}."
                    )

                iterables[1] += [(sub, ses, acq)]

    bids_datasource.iterables = iterables

    return bids_datasource


def create_bids_datasink(
    out_dir,
    pipeline_name,
    strip_dir,
    datatype="anat",
    name=None,
    rec_label=None,
    seg_label=None,
    surf_label=None,
    desc_label=None,
    custom_subs=None,
    custom_regex_subs=None,
):
    """
    Creates a BIDS-compatible datasink using parameterization and
    regex substitutions.
    Organizes outputs into:
    <out_dir>/derivatives/<pipeline_name>/sub-<ID>/[ses-<ID>/]
    <datatype>/<BIDS_filename>
    """
    if not strip_dir:
        raise ValueError(
            "`strip_dir` (Nipype work dir base path) is required."
        )
    if name is None:
        name = f"{pipeline_name}_datasink"

    datasink = pe.Node(
        nio.DataSink(
            base_directory=out_dir, parameterization=True, strip_dir=strip_dir
        ),
        name=name,
    )

    regex_subs = []

    bids_derivatives_root = out_dir  # we already pass the bids derivatives

    if pipeline_name == "preprocessing":
        if desc_label == "brain":
            # ** Rule 0: Brain mask **
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"(?<!dilated)_mask",
                    extension_pattern=r"nii(?:\.gz)?",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="mask"
                )
            )

        # ** Rule 1: Preprocessing Stacks (Denoised) **
        if desc_label == "denoised":
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"_T2w",
                    extension_pattern=r"nii(?:\.gz)?",
                    input_path_pattern=r".*?/?_Denoising.*/",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="T2w"
                )
            )
        # ** Rule 1 bis: Preprocessing Stacks (Bias corrected) **
        if desc_label == "biascorrected":
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"_T2w",
                    extension_pattern=r"nii(?:\.gz)?",
                    input_path_pattern=r".*?/?_BiasCorrection.*/",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="T2w"
                )
            )
        # ** Rule 1 ter: Preprocessing Stacks (Cropped) **
        if desc_label == "cropped":
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"_T2w",
                    extension_pattern=r"nii(?:\.gz)?",
                    input_path_pattern=r".*?/?_Cropping.*/",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="T2w"
                )
            )
        # ** Rule 2: Preprocessing Masks (Dilated) **
        if desc_label == "dilated":
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"_dilated_mask",
                    extension_pattern=r"nii(?:\.gz)?",
                    input_path_pattern=r".*?/?_MaskDilation.*/",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="mask"
                )
            )
        # ** Rule 2 bis: Preprocessing Masks (Cropped) **
        if desc_label == "cropped":
            regex_subs.extend(
                build_bids_entity_substitutions(
                    output_root=bids_derivatives_root,
                    datatype=datatype,
                    input_filename_pattern=r"[^/]*?(?:_(?P<run>run-\d+))?"
                                           r"_dilated_mask",
                    extension_pattern=r"nii(?:\.gz)?",
                    input_path_pattern=r".*?/?_Cropping.*/",
                    output_label=rf"\g<run>_desc-{desc_label}",
                    output_suffix="mask"
                )
            )

    # ** Rule 3: Reconstruction Output **
    if rec_label and not seg_label and pipeline_name != "preprocessing":
        regex_subs.extend(
            build_bids_entity_substitutions(
                output_root=bids_derivatives_root,
                datatype=datatype,
                input_filename_pattern=r"(?:[^/]+)",
                extension_pattern=r"nii(?:\.gz)?",
                output_label=f"rec-{rec_label}",
                output_suffix="T2w"
            )
        )

    # ** Rule 4: Segmentation Output **
    if seg_label and pipeline_name != "preprocessing":
        seg_mapping = {
            "bounti": "input_srr-mask-brain_bounti-19",
            "fetalsynthseg": "seg-fetalsynthseg_pred",
            "multibounti": "multi_tissue_bounti_label"
        }
        seg_filename = seg_mapping.get(seg_label, "pred")
        label = f"_rec-{rec_label}" if rec_label else ""
        label += f"_seg-{seg_label}" if seg_label else ""
        regex_subs.extend(
            build_bids_entity_substitutions(
                output_root=bids_derivatives_root,
                datatype=datatype,
                input_filename_pattern=seg_filename,
                extension_pattern=r"nii(?:\.gz)?",
                output_label=label,
                output_suffix="dseg",
            )
        )

    # ** Rule 5/6: Surface outputs (.gii) and (.stl) **
    if surf_label:
        label = f"_rec-{rec_label}" if rec_label else ""
        label += f"_seg-{seg_label}" if seg_label else ""

        regex_subs.extend(
            build_bids_entity_substitutions(
                output_root=bids_derivatives_root,
                datatype=datatype,
                input_filename_pattern=r"(?P<stem>[^/]+)",
                extension_pattern=r"(?:gii|stl)",
                output_label=label,
                output_suffix=r"\g<stem>"
            )
        )

    # --- Generic cleanup rules (unchanged, but keep them
    # after the mapping rules) ---
    regex_subs.extend(
        [
            (r"sub-sub-", r"sub-"),
            (r"ses-ses-", r"ses-"),
            (r"acq-acq-", r"acq-"),
            (r"_+", "_"),
            (r"(/)_", r"\1"),
            (r"(_)\.", r"\."),
            (r"-+", "-"),
            (r"//+", "/"),
            (r"[\\/]$", ""),
            (r"_ses-None", ""),  # in case something injected a None
            (r"_acq-None", ""),  # in case something injected a None
            (r"(\.nii\.gz)\1+$", r"\1"),
            (r"(\.nii)\1+$", r"\1"),
        ]
    )

    # Add custom regex substitutions
    if custom_regex_subs:
        regex_subs.extend(custom_regex_subs)

    datasink.inputs.regexp_substitutions = regex_subs

    # Add custom simple substitutions
    final_subs = []
    if custom_subs:
        final_subs.extend(custom_subs)
    datasink.inputs.substitutions = final_subs

    return datasink


def create_datasink(
    iterables, name="output", params_subs={}, params_regex_subs={}
):
    """
    Deprecated. Creates a data sink node for reformatting and organizing
    relevant outputs.

    From: https://github.com/Macatools/macapype (adapted)

    Args:
        iterables (list or tuple): A collection of iterables, containing
                                   subject and session information.
        name (str, optional): The name for the data sink container.
                              Defaults to "output".
        params_subs (dict, optional): A dictionary of parameter substitutions
                                      to apply to output paths. Defaults to
                                      an empty dictionary.
        params_regex_subs (dict, optional): A dictionary of regular
                                            expression-based substitutions
                                            to apply to output paths.
                                            Defaults to an empty dictionary.

    Returns:
        pe.Node: A Pipeline Engine Node representing the configured datasink.
    """

    print("Datasink name: ", name)

    # Create the datasink node
    datasink = pe.Node(nio.DataSink(), name=name)

    # Generate subject folders with session and subject information
    subjFolders = [
        (
            "_acquisition_%s_session_%s_subject_%s" % (acq, ses, sub),
            "sub-%s/ses-%s/anat" % (sub, ses),
        )
        for (sub, ses, acq) in iterables[1]  # doublecheck
    ]

    print("subjFolders: ", subjFolders)

    # Load parameter substitutions from the 'subs.json' file
    json_subs = op.join(op.dirname(op.abspath(__file__)), "subs.json")
    dict_subs = json.load(open(json_subs, encoding="utf-8"))
    dict_subs.update(params_subs)  # Override with any provided substitutions

    subs = [(key, value) for key, value in dict_subs.items()]
    subjFolders.extend(subs)  # Add parameter substitutions to folders

    datasink.inputs.substitutions = subjFolders

    # Load regex-based substitutions from the 'regex_subs.json' file
    json_regex_subs = op.join(
        op.dirname(op.abspath(__file__)), "regex_subs.json"
    )
    dict_regex_subs = json.load(open(json_regex_subs, encoding="utf-8"))

    # Update with provided regex substitutions
    dict_regex_subs.update(params_regex_subs)

    regex_subs = [(key, value) for key, value in dict_regex_subs.items()]
    datasink.inputs.regexp_substitutions = regex_subs

    return datasink


def get_gestational_age(bids_dir, T2):
    """
    Retrieve the gestational age for a specific subject from a BIDS dataset.

    Args:
        bids_dir : The file path to the root of the BIDS dataset,
            which must contain a 'participants.tsv' file.
        T2 : The path of the image. We can get the subject id from there if
            it follows a BIDS format.
    Returns:
        gestational_age : The gestational age of the subject.

    """
    import pandas as pd
    import os

    participants_path = f"{bids_dir}/participants.tsv"

    try:
        df = pd.read_csv(participants_path, delimiter="\t")
    except FileNotFoundError:
        raise FileNotFoundError(f"participants.tsv not found in {bids_dir}")

    # TODO This T2[0] not really clean
    subject_id = os.path.basename(T2).split("_")[0]
    try:
        gestational_age = df.loc[
            df["participant_id"] == f"{subject_id}", "gestational_age"
        ].values[0]
    except KeyError:
        raise KeyError(
            "Column 'gestational_age' not found in participants.tsv"
        )
    except IndexError:
        raise IndexError(
            f"Subject sub-{subject_id} not found in participants.tsv"
        )

    return gestational_age


def get_label_from_files(data_dir, label, suffix,
                         datatype="anat", extension=[".nii", ".nii.gz"]):
    """
    Return the value of a BIDS label (for example 'rec' or 'seg') from
    files in data_dir.

    Args:
        data_dir (str): Root directory of the BIDS dataset.
        label (str): BIDS label name, e.g. 'rec' or 'seg'.
        suffix (str or list[str]): Suffix filter for the BIDSLayout get
                    method, e.g. "T2w", "dseg".
        datatype (str or list[str], optionnal): Datatype filter for the
            BIDSLayout get method, e.g. "anat".
        extension (str or list[str], optionnal): Extension filter for the
            BIDSLayout get method, e.g. ".nii.gz", ".nii".
    Returns:
        str or None: The label value, e.g. 'nesvor', 'bounti',
            or None if not found.
    """
    layout = BIDSLayout(data_dir, validate=False)
    files = layout.get(
        datatype=datatype,
        suffix=suffix,
        extension=extension,
        return_type="filename",
    )
    pattern = re.compile(rf"_{label}-([A-Za-z0-9+]+)(?:_|\.|-)")
    for f in files:
        basename = os.path.basename(f)
        match = pattern.search(basename)
        if match:
            return match.group(1)
        else:
            return None


def create_description_file(out_dir, algo, prev_desc=None, cfg=None):
    """Create a dataset_description.json file in the derivatives folder.
    TODO: should look for the extra parameters and also add them

    Args:
        args : Dictionary containing the arguments passed to the script.
        container_type : Type of container used to run the algorithm.
    """
    if not os.path.exists(os.path.join(out_dir, "dataset_description.json")):
        description = {
            "Name": algo,
            "Version": "1.0",
            "BIDSVersion": "1.7.0",
            "PipelineDescription": {
                "Name": algo,
            },
            "GeneratedBy": [
                {
                    "Name": algo,
                }
            ],
        }

        if prev_desc is not None:
            with open(prev_desc, "r") as f:
                prev_desc = json.load(f)
                description["GeneratedBy"].append({"Name": prev_desc["Name"]})
        if cfg is not None:
            description["Config"] = OmegaConf.to_container(cfg, resolve=True)
        with open(
            os.path.join(
                out_dir,
                "dataset_description.json",
            ),
            "w",
            encoding="utf-8",
        ) as outfile:
            json.dump(description, outfile, indent=4)


def build_bids_entity_substitutions(
    output_root,
    datatype,
    input_filename_pattern,
    extension_pattern,
    output_label,
    output_suffix,
    input_path_pattern=r".*/"
):
    """Build DataSink regex substitutions for all session/acquisition cases.

    Args:
        output_root: Destination directory, such as ``/out``.
        datatype: BIDS datatype directory, such as ``anat``.
        input_filename_pattern: Regex matching the input filename stem,
            without its ``.nii`` or ``.nii.gz`` extension.
        extension_pattern: Regex matching the extensions, e.g.
            ``nii``, `nii.gz`` for nifti files or
            ``gii``, ``stl`` for surface files.
        output_label: BIDS entities to append after subject/session/
            acquisition entities, e.g. ``seg-bounti`` or
            ``rec-nesvor_seg-bounti``.
        output_suffix: BIDS suffix to append befor extension,
            e.g. ``T2w`` or ``dseg``.
        input_path_pattern: specific path to match to the file to rename,
            in particular, for preprocessing files.
            Default is: .*/ (no specific path)
    Returns:
        List of four ``(pattern, replacement)`` pairs suitable for
        ``datasink.inputs.regexp_substitutions``.
    """
    root_pattern = re.escape(output_root)
    extension_regex = rf"(?P<ext>\.{extension_pattern})$"

    layouts = [
        (
            rf".*?_?acquisition_(?P<acq>[^_/]+)"
            rf"_session_(?P<ses>[^_/]+)_subject_(?P<sub>[^_/]+)"
            rf"{input_path_pattern}",
            rf"{output_root}/sub-\g<sub>/ses-\g<ses>/{datatype}"
            rf"/sub-\g<sub>_ses-\g<ses>_acq-\g<acq>"
            rf"_{output_label}_{output_suffix}\g<ext>",
        ),
        (
            rf"(?!.*?_?acquisition_[^_/]+)"
            rf".*?_?session_(?P<ses>[^_/]+)_subject_(?P<sub>[^_/]+)"
            rf"{input_path_pattern}",
            rf"{output_root}/sub-\g<sub>/ses-\g<ses>/{datatype}"
            rf"/sub-\g<sub>_ses-\g<ses>_{output_label}"
            rf"_{output_suffix}\g<ext>",
        ),
        (
            rf"(?!.*?_?session_[^_/]+)"
            rf".*?_?acquisition_(?P<acq>[^_/]+)_subject_(?P<sub>[^_/]+)"
            rf"{input_path_pattern}",
            rf"{output_root}/sub-\g<sub>/{datatype}"
            rf"/sub-\g<sub>_acq-\g<acq>_{output_label}"
            rf"_{output_suffix}\g<ext>",
        ),
        (
            rf"(?!.*?_?acquisition_[^_/]+)(?!.*?_?session_[^_/]+)"
            rf".*?_?subject_(?P<sub>[^_/]+){input_path_pattern}",
            rf"{output_root}/sub-\g<sub>/{datatype}"
            rf"/sub-\g<sub>_{output_label}_{output_suffix}\g<ext>",
        ),
    ]

    return [
        (
            rf"^{root_pattern}/{path_pattern}"
            rf"{input_filename_pattern}{extension_regex}",
            replacement,
        )
        for path_pattern, replacement in layouts
    ]
