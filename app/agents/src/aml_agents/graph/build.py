"""Graph wiring."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from aml_agents.graph.nodes import (
    Nodes,
    after_citation_check,
    after_close_memo,
    after_decision,
    after_sar_writer,
)
from aml_agents.graph.state import CaseState

ANALYSTS = ["txn_analyst", "network_analyst", "screening"]
Graph = CompiledStateGraph[CaseState, None, CaseState, CaseState]


def build_graph(nodes: Nodes, checkpointer: BaseCheckpointSaver[Any]) -> Graph:
    g = StateGraph(CaseState)
    g.add_node("intake", nodes.intake)
    g.add_node("txn_analyst", nodes.txn_analyst)
    g.add_node("network_analyst", nodes.network_analyst)
    g.add_node("screening", nodes.screening)
    g.add_node("aggregator", nodes.aggregator)
    g.add_node("decision", nodes.decision)
    g.add_node("close_memo", nodes.close_memo)
    g.add_node("sar_writer", nodes.sar_writer)
    g.add_node("citation_check", nodes.citation_check)
    g.add_node("human_review", nodes.human_review)
    g.add_node("finalize", nodes.finalize)

    g.add_edge(START, "intake")
    for analyst in ANALYSTS:
        g.add_edge("intake", analyst)
    g.add_edge(ANALYSTS, "aggregator")  # waits for all three
    g.add_edge("aggregator", "decision")
    g.add_conditional_edges("decision", after_decision)
    g.add_conditional_edges("close_memo", after_close_memo)
    g.add_conditional_edges("sar_writer", after_sar_writer)
    g.add_conditional_edges("citation_check", after_citation_check)
    g.add_edge("human_review", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
