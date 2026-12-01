"""Compatibility imports for the public Code Graph store."""

from documa.codegraph.errors import CodeGraphError as CodeGraphError
from documa.codegraph.models import (
    CODE_GRAPH_SCHEMA_VERSION as CODE_GRAPH_SCHEMA_VERSION,
)
from documa.codegraph.paths import (
    SYNC_LOCK_TIMEOUT_SECONDS as SYNC_LOCK_TIMEOUT_SECONDS,
)
from documa.codegraph.paths import codegraph_root as codegraph_root
from documa.codegraph.paths import index_path as index_path
from documa.codegraph.paths import workspace_id_for_root as workspace_id_for_root
from documa.codegraph.query_store import _freshness as _freshness
from documa.codegraph.query_store import clear_code_graph as clear_code_graph
from documa.codegraph.query_store import code_graph_status as code_graph_status
from documa.codegraph.query_store import open_code_graph as open_code_graph
from documa.codegraph.repository import _metadata as _metadata
from documa.codegraph.repository import graph_counts as graph_counts
from documa.codegraph.repository import graph_coverage as graph_coverage
from documa.codegraph.repository import (
    graph_receipt_index_digest as graph_receipt_index_digest,
)
from documa.codegraph.scope import _is_selected as _is_selected
from documa.codegraph.sync_state import sync_code_graph as sync_code_graph

from documa.codegraph.query_store import (
    restore_code_graph_backup as restore_code_graph_backup,
)
