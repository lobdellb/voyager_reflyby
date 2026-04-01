import argparse
from voyager_flyby.pipeline import run_pipeline

def main():
    parser = argparse.ArgumentParser(description="Voyager Flyby Image Processing Toolkit")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Ingest command
    ingest_parser = subparsers.add_parser("ingest", help="Ingest and process Voyager images")
    ingest_parser.add_argument("--source", type=str, required=False, default="source_files", help="Path to source directory or file (e.g. source_files/)")

    args = parser.parse_args()

    if args.command == "ingest":
        print(f"Ingesting images from {args.source}...")
        run_pipeline(args.source)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
