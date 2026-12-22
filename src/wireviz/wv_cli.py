# -*- coding: utf-8 -*-

import os
import subprocess
import sys
from pathlib import Path

import click

if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import wireviz.wireviz as wv
from wireviz import APP_NAME, __version__
from wireviz.wv_helper import file_read_text
from wireviz.wv_layout import layout_path_for

format_codes = {
    # "c": "csv",
    "g": "gv",
    "h": "html",
    "p": "png",
    # "P": "pdf",
    "s": "svg",
    "t": "tsv",
}

epilog = "The -f or --format option accepts a string containing one or more of the "
epilog += "following characters to specify which file types to output:\n"
epilog += ", ".join([f"{key} ({value.upper()})" for key, value in format_codes.items()])


@click.command(
    epilog=epilog,
    no_args_is_help=True,
    context_settings=dict(help_option_names=["-h", "--help"]),
)
@click.argument("file", nargs=-1)
@click.option(
    "-f",
    "--format",
    default="hpst",
    type=str,
    show_default=True,
    help="Output formats (see below).",
)
@click.option(
    "-p",
    "--prepend",
    default=[],
    multiple=True,
    type=Path,
    help="YAML file to prepend to the input file (optional).",
)
@click.option(
    "-o",
    "--output-dir",
    default=None,
    type=Path,
    help="Directory to use for output files, if different from input file directory.",
)
@click.option(
    "-O",
    "--output-name",
    default=None,
    type=str,
    help="File name (without extension) to use for output files, if different from input file name.",
)
@click.option(
    "-e",
    "--edit",
    is_flag=True,
    default=False,
    help="Open FILE in the interactive layout editor (browser). "
    "Saved block positions go to <FILE>.layout.yml.",
)
@click.option(
    "--port",
    default=0,
    type=int,
    show_default=True,
    help="Port for --edit (0: any free port).",
)
@click.option(
    "--no-browser",
    is_flag=True,
    default=False,
    help="With --edit: do not open a browser, only print the URL.",
)
@click.option(
    "--after-build",
    default=None,
    type=str,
    help="Shell command run in the input file's folder after each build "
    "(also after each Save in --edit). {stem} is replaced with the input file "
    "name without extension.",
)
@click.option(
    "-V",
    "--version",
    is_flag=True,
    default=False,
    help=f"Output {APP_NAME} version and exit.",
)
def wireviz(
    file,
    format,
    prepend,
    output_dir,
    output_name,
    edit,
    port,
    no_browser,
    after_build,
    version,
):
    """
    Parses the provided FILE and generates the specified outputs.
    """
    print()
    print(f"{APP_NAME} {__version__}")
    if version:
        return  # print version number only and exit

    # get list of files
    try:
        _ = iter(file)
    except TypeError:
        filepaths = [file]
    else:
        filepaths = list(file)

    # determine output formats
    output_formats = []
    for code in format:
        if code in format_codes:
            output_formats.append(format_codes[code])
        else:
            raise Exception(f"Unknown output format: {code}")
    output_formats = tuple(sorted(set(output_formats)))
    output_formats_str = (
        f'[{"|".join(output_formats)}]'
        if len(output_formats) > 1
        else output_formats[0]
    )

    # check prepend file
    if len(prepend) > 0:
        prepend_input = ""
        for prepend_file in prepend:
            prepend_file = Path(prepend_file)
            if not prepend_file.exists():
                raise Exception(f"File does not exist:\n{prepend_file}")
            print("Prepend file:", prepend_file)

            prepend_input += file_read_text(prepend_file) + "\n"
    else:
        prepend_input = ""

    if edit and len(filepaths) != 1:
        raise Exception("--edit takes exactly one input file")

    # run WireVIz on each input file
    for file in filepaths:
        file = Path(file)
        if not file.exists():
            raise Exception(f"File does not exist:\n{file}")

        # file_out = file.with_suffix("") if not output_file else output_file
        file = file.resolve()  # absolute, so --edit can change the working directory
        _output_dir = file.parent if not output_dir else Path(output_dir).resolve()
        _output_name = file.stem if not output_name else output_name

        print("Input file:  ", file)
        print(
            "Output file: ", f"{Path(_output_dir / _output_name)}.{output_formats_str}"
        )

        yaml_input = file_read_text(file)
        file_dir = file.parent

        yaml_input = prepend_input + yaml_input
        image_paths = {file_dir}
        for p in prepend:
            image_paths.add(Path(p).resolve().parent)

        def build_outputs(file=file, _output_dir=_output_dir, _output_name=_output_name):
            # read the YAML file again, so edits made while the editor runs are used
            wv.parse(
                prepend_input + file_read_text(file),
                output_formats=output_formats,
                output_dir=_output_dir,
                output_name=_output_name,
                image_paths=list(image_paths),
                layout_file=layout_path_for(file),
            )
            if after_build:
                cmd = after_build.replace("{stem}", file.stem)
                print("After build: ", cmd)
                subprocess.run(cmd, shell=True, cwd=file.parent, check=True)

        if edit:
            from wireviz.wv_editor import EditorSession, serve

            os.chdir(file.resolve().parent)  # resolve relative image paths like a build
            session = EditorSession(
                yaml_file=file.resolve(),
                layout_file=layout_path_for(file.resolve()),
                prepend_input=prepend_input,
                image_paths=[Path(p).resolve() for p in image_paths],
                build_outputs=build_outputs,
            )
            serve(session, port=port, open_browser=not no_browser)
            return

        build_outputs()

    print()


if __name__ == "__main__":
    wireviz()
