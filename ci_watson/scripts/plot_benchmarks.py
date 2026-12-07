from argparse import ArgumentParser

from ci_watson.resource_tracker_utils import plot_benchmarks_per_dir
from ci_watson.version import version as ci_watson_version

__all__ = []


def main():
    parser = ArgumentParser(description="Visualize benchmarks for given directory. See API documentation for ci_watson.resource_tracker_utils.plot_benchmarks_per_dir() for more details.")
    parser.add_argument(
        "csvdir",
        help="Directory containing CSV files with benchmarks.",
    )
    parser.add_argument(
        "outdir",
        help="Directory for output plots.",
    )
    parser.add_argument(
        "--date-min",
        type=str,
        default="",
        help="Only plot dates on or after this YYYY-MM-DD.",
    )
    parser.add_argument(
        "--date-max",
        type=str,
        default="",
        help="Only plot dates on or before this YYYY-MM-DD.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"ci-watson {ci_watson_version}",
        help="Print package version and exit.",
    )

    args = parser.parse_args()
    csvdir = args.csvdir
    outdir = args.outdir
    date_min = args.date_min
    date_max = args.date_max
    all_png = plot_benchmarks_per_dir(csvdir, outdir, date_min=date_min, date_max=date_max)
    extra_log = ""
    if date_min:
        extra_log += f" >={date_min}"
    if date_max:
        extra_log += f" <={date_max}"
    print(f"Benchmark plots for {csvdir}{extra_log} written to {outdir}:")
    for one_png in all_png:
        print(f"  {one_png}")


if __name__ == "__main__":
    main()
