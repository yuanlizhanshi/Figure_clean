"""Usage: python examples/basic_usage.py input.pdf output.ai"""
import argparse
from figureclean import export_ai

parser = argparse.ArgumentParser()
parser.add_argument("source")
parser.add_argument("output")
args = parser.parse_args()
export_ai(args.source, args.output)
