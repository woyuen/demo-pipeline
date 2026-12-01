"""The pipeline's gate logic: contract-driven preparations and audits (D7).

Stdlib-only Python. Each module implements one gate's preparation (input
validation, failing closed and naming what is missing) and its audit logic;
shell survives only as thin execution wrappers under ci/.
"""
