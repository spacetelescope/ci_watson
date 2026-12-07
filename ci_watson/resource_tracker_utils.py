"""Functions for interpreting resource_tracker outputs."""

import glob
import os
from collections import defaultdict
from datetime import datetime, UTC
from functools import partial, Placeholder
from pathlib import Path
from xml.etree import ElementTree as ET

__all__ = [
    "parse_single_junit_result_xml",
    "write_benchmarks_per_tst",
    "read_benchmarks_per_tst",
    "plot_benchmarks_per_tst",
    "plot_benchmarks_per_dir",
]

_date_format = "%Y-%m-%dT%H:%M:%S.%f%z"


def parse_single_junit_result_xml(source):
    """
    Parse a single junit result XML output.

    Parameters
    ----------
    source : str or fileobj
        Filename or file object containing XML data.

    Returns
    -------
    test_date : str
        Date the test was run.

    peakmem_dict : dict
        Dictionary mapping a test to another dictionary
        containing its benchmark statistics, e.g.::

            {
                (classname, name): {
                    "passed": 1,
                    "peakmem": 0.1,
                    "time": 10
                }
            }

    Raises
    ------
    ValueError
        Unexpected XML layout.
    """

    # Create the Element Tree object from the XML file and get the top level root.
    tree = ET.parse(source)
    root = tree.getroot()

    # Save all the info into the following dictionary.
    peakmem_dict = defaultdict(dict)

    # The first element is called testsuites, this only contains one testsuite, which
    # has the datetime in which the tests were ran, variable called timestamp, in UT.
    test_date = None
    for element in root.iter("testsuites"):
        items = element.findall("testsuite")[0]
        if items is not None:
            test_date = items.attrib["timestamp"]
            break
        else:
            raise ValueError("XML format change!")

    if test_date is None:
        raise ValueError("No test date found in XML file.")

    # All test cases will be under the testsuite element, as follows:
    #
    # <testcase classname="pkg.module" name="test_name" time="16.539">
    #   <failure message="...">...</failure>
    #   <properties>
    #     <property name="tracked-peakmem" value="802075618"/>
    #     <property name="tracked-time" value="16.49477450037375"/>
    #   </properties>
    # </testcase>
    #
    for element in root.iter("testcase"):
        tracked_mem_elements = element.findall("properties/property")

        # If this list does not exist, no memory peak was recorded.
        if not tracked_mem_elements:
            continue

        # Some tests have the same name but are in different modules,
        # so we need tuple as unique key.
        # Also make sure the names are friendly for filename
        # serialization later.
        classname = element.attrib["classname"].replace(".", "__")
        testname = element.attrib["name"].replace("/", "__")
        key = (classname, testname)

        # Save the peak memory (bytes) and run time (seconds).
        for prop in tracked_mem_elements:
            for attrname in ("peakmem", "time"):
                if prop.attrib["name"] == f"tracked-{attrname}":
                    peakmem_dict[key][attrname] = prop.get("value")

        # Save the test status.
        failure = element.findall("failure")
        if failure:
            peakmem_dict[key]["passed"] = 0
        else:
            peakmem_dict[key]["passed"] = 1

    return test_date, peakmem_dict


def _key_to_filename(key):
    """Serialize key from peakmem_dict into filename."""
    classname, testname = key
    return f"{classname}__{testname}.csv"


# The _tst instead of _test so pytest will not collect this.
def write_benchmarks_per_tst(source, strun_verfile="", outdir="."):
    """
    Rewrite junit output for per-test benchmark ingestion.

    Parameters
    ----------
    source : str or fileobj
        Filename or file object containing XML data
        to be parsed by :func:`parse_single_junit_result_xml`.

    strun_verfile : str
        Additional file with ``strun --version`` output for
        the version combo that generated ``source``.
        This file is needed because junit does not store the info
        but we want to track it for benchmark results over time.
        It is a plain text file with the following content::

            stpipe: A.B.C
            jwst: X.Y.Z

    outdir : str
        Output directory where one file per test will be
        written to. These files are meant to be updated
        over time. If a file exists, it will be appended to;
        otherwise, a new file will be created. Old contents
        are not re-validated nor checked for duplicates.

    Returns
    -------
    file_list : list of str
        List of written files for auditing.
    """
    test_date, peakmem_dict = parse_single_junit_result_xml(source)
    outpath = Path(outdir)
    file_list = []

    if strun_verfile:
        origlines = Path(strun_verfile).read_text()
        versions = dict(map(str.strip, c.split(":")) for c in origlines.strip().split("\n"))
    else:
        versions = {"stpipe": "unknown", "jwst": "unknown"}

    for key, val in peakmem_dict.items():
        fname = outpath / _key_to_filename(key)
        file_list.append(str(fname))
        if not fname.exists():
            with open(fname, "w") as fout:
                fout.write(f"# classname: {key[0]}\n")
                fout.write(f"# testname: {key[1]}\n")
                fout.write("test_date,passed,peakmem,time,stpipe,jwst\n")
                fout.write(f"{test_date},{val['passed']},{val['peakmem']},{val['time']},{versions['stpipe']},{versions['jwst']}\n")
        else:
            with open(fname, "a") as fout:
                fout.write(f"{test_date},{val['passed']},{val['peakmem']},{val['time']},{versions['stpipe']},{versions['jwst']}\n")

    return file_list


def read_benchmarks_per_tst(csvfile):
    """
    Read in data generated by :func:`write_benchmarks_per_tst`.

    .. note:: This needs astropy to be installed.

    Parameters
    ----------
    csvfile : str
        CSV file with pre-defined format.

    Returns
    -------
    tbl : QTable
        Astropy QTable with benchmark data.
        Class and test names are in table metadata.
    """
    try:
        from astropy import units as u
        from astropy.table import QTable
    except ImportError:
        raise ImportError("Install astropy to use this function") from None

    tbl = QTable.read(
        csvfile,
        format="ascii.csv",
        comment="#",
        guess=False,
        units={"peakmem": u.byte, "time": u.s},
    )

    # Make metadata more easily accessible.
    comments = tbl.meta["comments"]
    d = dict(map(str.strip, c.split(":")) for c in comments)
    del tbl.meta["comments"]
    tbl.meta.update(d)

    return tbl


def plot_benchmarks_per_tst(csv_input, date_min="", date_max="", savefig=""):
    """
    Visualize benchmark statistics for a single test.

    .. note:: This needs astropy and matplotlib to be installed.

    Parameters
    ----------
    csvfile : str or QTable
        CSV file for input into or Astropy QTable returned by
        :func:`read_benchmarks_per_tst`.

    date_min, date_max : str
        Min and max date range (inclusive) to plot in the format of YYYY-MM-DD.
        If not given, all the data points are shown.

    savefig : str
        If provided, generated plot will be saved to the
        given file path and interactive mode is disabled.
        Otherwise, interactive mode is enabled
        (whether the plot actually shows up or not
        depends on your terminal settings).
    """
    try:
        import matplotlib as mpl
        import matplotlib.pyplot as plt
        import numpy as np
        from astropy import units as u
        from astropy.table import QTable
    except ImportError:
        raise ImportError("Install astropy and matplotlib to use this function") from None

    if not isinstance(csv_input, QTable):
        tbl = read_benchmarks_per_tst(csv_input)
    else:
        tbl = csv_input

    if date_min:
        date_min = datetime.strptime(date_min, "%Y-%m-%d").replace(tzinfo=UTC)
    if date_max:
        date_max = datetime.strptime(date_max, "%Y-%m-%d").replace(tzinfo=UTC)

    col2date = partial(datetime.strptime, Placeholder, _date_format)
    date_tst = np.asarray(list(map(col2date, tbl["test_date"])))
    if date_min and date_max:
        i = (date_tst >= date_min) & (date_tst <= date_max)
    elif date_min:
        i = date_tst >= date_min
    elif date_max:
        i = date_tst <= date_max
    else:
        i = np.indices(date_tst.shape)

    passed = tbl["passed"].data[i].ravel()
    mcolor = ["g" if p else "r" for p in passed]
    peakmem_unit = "MB"
    peakmem = tbl["peakmem"][i].to_value(peakmem_unit).ravel()
    runtime = tbl["time"][i].ravel()
    xticks = date_tst[i].ravel()
    plot_title = tbl.meta['testname']

    # Uncomment for more verbose option for plot title.
    # plot_title = f"{tbl.meta['classname']}::{tbl.meta['testname']}"

    if savefig:
        plt.ioff()
    else:
        plt.ion()

    mpl.rcParams["axes.formatter.useoffset"] = False
    fig = plt.figure()
    gs = fig.add_gridspec(2, hspace=0)
    axes = gs.subplots(sharex=True)

    ax0 = axes[0]
    ax0.grid(visible=True, c="k", ls=":")
    ax0.scatter(xticks, peakmem, c=mcolor, marker="o")
    ax0.set_title(plot_title)
    ax0.set_ylabel(f"mem ({peakmem_unit})")

    ax1 = axes[1]
    ax1.grid(visible=True, c="k", ls=":")
    ax1.scatter(xticks, runtime.value, c=mcolor, marker="o")
    ax1.set_ylabel(f"t ({runtime.unit})")
    ax1.tick_params(axis="x", rotation=90)

    plt.tight_layout()
    plt.draw()
    if savefig:
        fig.savefig(savefig)


def plot_benchmarks_per_dir(input_dir, output_dir, date_min="", date_max=""):
    """
    Visualize benchmark statistics for all tests in a given directory.

    This function runs :func:`plot_benchmarks_per_tst` multiple times
    in non-interactive mode. Any existing plots will be silently
    overwritten.

    .. note:: This needs astropy and matplotlib to be installed.

    Parameters
    ----------
    input_dir : str
        Directory containing CSV files from :func:`write_benchmarks_per_tst`.

    output_dir : str
        Directory where output plots will be stored. Each plot is a
        PNG file with the same prefix as input CSV.

    date_min, date_max : str
        Min and max date range (inclusive) to plot in the format of YYYY-MM-DD.
        If not given, all the data points are shown.

    Returns
    -------
    all_png : list of str
        List of written files for auditing.
    """
    outpath = Path(output_dir)
    all_csv = sorted(glob.glob(os.path.join(input_dir, "*.csv")))
    all_png = []

    for csvfile in all_csv:
        csvpath = Path(csvfile)
        pngfile = str(outpath / csvpath.stem) + ".png"
        plot_benchmarks_per_tst(csvfile, date_min=date_min, date_max=date_max, savefig=pngfile)
        all_png.append(pngfile)

    return all_png
