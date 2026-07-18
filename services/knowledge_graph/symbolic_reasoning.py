"""
AegisDX Symbolic Reasoning Engine — Custom Datalog-style Rule Engine.

Provides forward and backward chaining over the causal knowledge graph
for traceable "why" answers. Combines rule-based reasoning with LLM
narrative generation for explainability.

Architecture: §4 Module 7 — Neuro-Symbolic Reasoning.
"""
import logging
from typing import Dict, Any, List, Optional, Set, Tuple
from dataclasses import dataclass, field
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.knowledge_graph.causal_graph import KnowledgeGraphLayer

logger = logging.getLogger("symbolic_reasoning")


@dataclass
class Fact:
    """A logical fact in the reasoning system."""
    predicate: str      # e.g., "causes", "depends_on", "mitigated_by"
    subject: str        # e.g., "cause-kafka-lag"
    object: str         # e.g., "INC-101"
    confidence: float = 1.0
    evidence: str = ""

    @property
    def key(self) -> str:
        return f"{self.predicate}({self.subject},{self.object})"

    def __hash__(self):
        return hash(self.key)

    def __eq__(self, other):
        return isinstance(other, Fact) and self.key == other.key


@dataclass
class Rule:
    """A reasoning rule that derives new facts from existing ones."""
    name: str
    description: str
    # Condition: list of predicate patterns to match
    # e.g., [("causes", "?X", "?Y"), ("causes", "?Y", "?Z")]
    conditions: List[Tuple[str, str, str]]
    # Conclusion: the derived fact pattern
    # e.g., ("transitively_causes", "?X", "?Z")
    conclusion: Tuple[str, str, str]
    confidence_decay: float = 0.9  # confidence multiplied at each derivation step


@dataclass
class ReasoningChain:
    """A traceable chain of reasoning steps."""
    query: str
    steps: List[Dict[str, Any]] = field(default_factory=list)
    conclusion: str = ""
    confidence: float = 0.0
    facts_used: List[Fact] = field(default_factory=list)


class SymbolicReasoningEngine:
    """
    Custom Datalog-style reasoning engine with forward and backward chaining.
    Integrates with the causal knowledge graph for traceable "why" answers.
    """

    def __init__(self, knowledge_graph: Optional[KnowledgeGraphLayer] = None, llm: Optional[BaseLLM] = None):
        self.kg = knowledge_graph
        self.llm = llm or get_llm()
        self.facts: Set[Fact] = set()
        self.rules: List[Rule] = []
        self.derived_facts: Set[Fact] = set()

        # Load default rules
        self._load_default_rules()

    def _load_default_rules(self):
        """Load the standard reasoning rules."""
        self.rules = [
            Rule(
                name="transitive_causation",
                description="If A causes B and B causes C, then A transitively causes C",
                conditions=[("causes", "?X", "?Y"), ("causes", "?Y", "?Z")],
                conclusion=("transitively_causes", "?X", "?Z"),
                confidence_decay=0.85
            ),
            Rule(
                name="dependency_impact",
                description="If service A depends on B and B has an incident, then A is impacted",
                conditions=[("depends_on", "?A", "?B"), ("has_incident", "?B", "?I")],
                conclusion=("impacted_by", "?A", "?I"),
                confidence_decay=0.80
            ),
            Rule(
                name="mitigation_applicability",
                description="If X causes Y and Y is mitigated by Z, then Z addresses root cause X",
                conditions=[("causes", "?X", "?Y"), ("mitigated_by", "?Y", "?Z")],
                conclusion=("addresses_root_cause", "?Z", "?X"),
                confidence_decay=0.75
            ),
            Rule(
                name="cascading_dependency",
                description="If A depends on B and B depends on C, then A transitively depends on C",
                conditions=[("depends_on", "?A", "?B"), ("depends_on", "?B", "?C")],
                conclusion=("transitively_depends_on", "?A", "?C"),
                confidence_decay=0.90
            ),
        ]

    # --- Fact Management ---

    def load_facts_from_graph(self):
        """Extract facts from the knowledge graph edges."""
        if not self.kg:
            return

        predicate_map = {
            "CAUSES": "causes",
            "DEPENDS_ON": "depends_on",
            "MITIGATED_BY": "mitigated_by",
            "PRECEDES": "precedes",
            "CORRELATES_WITH": "correlates_with",
        }

        for edge in self.kg._edges:
            pred = predicate_map.get(edge["edge_type"])
            if pred:
                self.facts.add(Fact(
                    predicate=pred,
                    subject=edge["source_id"],
                    object=edge["target_id"],
                    confidence=edge.get("confidence", 0.9),
                    evidence=edge.get("evidence", "")
                ))

        # Also add incident facts from nodes
        for node_id, node in self.kg._nodes.items():
            if node.get("type") == "Incident":
                self.facts.add(Fact(
                    predicate="is_incident",
                    subject=node_id,
                    object=node.get("description", ""),
                    confidence=1.0,
                    evidence="Direct observation"
                ))

        logger.info(f"Loaded {len(self.facts)} facts from knowledge graph.")

    def add_fact(self, predicate: str, subject: str, obj: str, confidence: float = 1.0, evidence: str = ""):
        """Manually add a fact to the knowledge base."""
        self.facts.add(Fact(predicate=predicate, subject=subject, object=obj, confidence=confidence, evidence=evidence))

    # --- Forward Chaining ---

    def forward_chain(self, max_iterations: int = 10) -> Set[Fact]:
        """
        Apply all rules repeatedly to derive new facts until fixpoint.
        Returns the set of newly derived facts.
        """
        all_derived = set()

        for iteration in range(max_iterations):
            new_facts = set()

            for rule in self.rules:
                derived = self._apply_rule_forward(rule)
                for fact in derived:
                    if fact not in self.facts and fact not in all_derived:
                        new_facts.add(fact)

            if not new_facts:
                logger.info(f"Forward chaining reached fixpoint after {iteration + 1} iterations. Derived {len(all_derived)} new facts.")
                break

            all_derived.update(new_facts)
            self.derived_facts.update(new_facts)

        return all_derived

    def _apply_rule_forward(self, rule: Rule) -> Set[Fact]:
        """Apply a single rule to derive new facts."""
        all_facts = self.facts | self.derived_facts
        bindings = self._find_bindings(rule.conditions, all_facts)
        derived = set()

        for binding in bindings:
            pred = rule.conclusion[0]
            subj = binding.get(rule.conclusion[1], rule.conclusion[1])
            obj = binding.get(rule.conclusion[2], rule.conclusion[2])

            # Calculate derived confidence
            conf = 1.0
            for cond in rule.conditions:
                cond_subj = binding.get(cond[1], cond[1])
                cond_obj = binding.get(cond[2], cond[2])
                for f in all_facts:
                    if f.predicate == cond[0] and f.subject == cond_subj and f.object == cond_obj:
                        conf = min(conf, f.confidence)
                        break
            conf *= rule.confidence_decay

            derived.add(Fact(
                predicate=pred,
                subject=subj,
                object=obj,
                confidence=conf,
                evidence=f"Derived via rule '{rule.name}'"
            ))

        return derived

    def _find_bindings(self, conditions: List[Tuple[str, str, str]], facts: Set[Fact]) -> List[Dict[str, str]]:
        """Find all variable bindings that satisfy the given conditions."""
        if not conditions:
            return [{}]

        first_cond = conditions[0]
        rest_conds = conditions[1:]
        results = []

        for fact in facts:
            binding = self._match_condition(first_cond, fact)
            if binding is not None:
                # Try to extend this binding with the remaining conditions
                sub_bindings = self._find_bindings_with_binding(rest_conds, facts, binding)
                results.extend(sub_bindings)

        return results

    def _find_bindings_with_binding(self, conditions: List[Tuple[str, str, str]], facts: Set[Fact], existing: Dict[str, str]) -> List[Dict[str, str]]:
        """Find bindings for remaining conditions given an existing partial binding."""
        if not conditions:
            return [existing]

        first_cond = conditions[0]
        rest_conds = conditions[1:]
        results = []

        # Substitute known variables
        resolved_pred = first_cond[0]
        resolved_subj = existing.get(first_cond[1], first_cond[1])
        resolved_obj = existing.get(first_cond[2], first_cond[2])

        for fact in facts:
            if fact.predicate != resolved_pred:
                continue

            new_binding = dict(existing)
            match = True

            # Match subject
            if resolved_subj.startswith("?"):
                new_binding[first_cond[1]] = fact.subject
            elif resolved_subj != fact.subject:
                match = False

            # Match object
            if match:
                if resolved_obj.startswith("?"):
                    new_binding[first_cond[2]] = fact.object
                elif resolved_obj != fact.object:
                    match = False

            if match:
                sub_bindings = self._find_bindings_with_binding(rest_conds, facts, new_binding)
                results.extend(sub_bindings)

        return results

    def _match_condition(self, condition: Tuple[str, str, str], fact: Fact) -> Optional[Dict[str, str]]:
        """Try to match a condition pattern against a fact, returning variable bindings or None."""
        pred, subj, obj = condition

        if pred != fact.predicate:
            return None

        binding = {}

        if subj.startswith("?"):
            binding[subj] = fact.subject
        elif subj != fact.subject:
            return None

        if obj.startswith("?"):
            binding[obj] = fact.object
        elif obj != fact.object:
            return None

        return binding

    # --- Backward Chaining (Why Queries) ---

    def backward_chain_why(self, target_id: str, max_depth: int = 5) -> ReasoningChain:
        """
        Answer "why did X happen?" by backward-chaining through CAUSES edges.
        Returns a traceable reasoning chain.
        """
        chain = ReasoningChain(query=f"Why did {target_id} happen?")
        visited = set()
        self._backward_chain_recursive(target_id, chain, visited, depth=0, max_depth=max_depth)

        if chain.steps:
            chain.confidence = min(step.get("confidence", 0) for step in chain.steps)
            chain.conclusion = f"The root causes of {target_id} have been identified through {len(chain.steps)} reasoning steps."
        else:
            chain.conclusion = f"No causal chain found for {target_id}."

        return chain

    def _backward_chain_recursive(self, target_id: str, chain: ReasoningChain, visited: Set[str], depth: int, max_depth: int):
        """Recursively backward-chain through CAUSES edges."""
        if depth >= max_depth or target_id in visited:
            return
        visited.add(target_id)

        all_facts = self.facts | self.derived_facts

        # Find all facts where something CAUSES the target
        for fact in all_facts:
            if fact.predicate == "causes" and fact.object == target_id:
                cause_node = self.kg._nodes.get(fact.subject, {}) if self.kg else {}
                target_node = self.kg._nodes.get(target_id, {}) if self.kg else {}

                step = {
                    "depth": depth,
                    "cause_id": fact.subject,
                    "cause_description": cause_node.get("description", cause_node.get("name", fact.subject)),
                    "effect_id": target_id,
                    "effect_description": target_node.get("description", target_node.get("name", target_id)),
                    "confidence": fact.confidence,
                    "evidence": fact.evidence,
                    "reasoning": f"'{cause_node.get('description', fact.subject)}' CAUSES '{target_node.get('description', target_id)}'"
                }
                chain.steps.append(step)
                chain.facts_used.append(fact)

                # Recurse upstream
                self._backward_chain_recursive(fact.subject, chain, visited, depth + 1, max_depth)

    # --- Explainability: Combine Solver + LLM ---

    async def explain_why(self, target_id: str) -> Dict[str, Any]:
        """
        Full explainability pipeline:
        1. Backward-chain to find the causal reasoning chain.
        2. Find applicable mitigations.
        3. Use LLM to generate a human-readable narrative.
        """
        # Step 1: Reasoning chain
        chain = self.backward_chain_why(target_id)

        # Step 2: Find mitigations
        mitigations = []
        if self.kg:
            mitigations = self.kg.get_mitigations(target_id)

        # Step 3: LLM narrative
        chain_text = "\n".join([
            f"  Step {i+1}: {s['reasoning']} (Confidence: {s['confidence']:.0%}, Evidence: {s['evidence']})"
            for i, s in enumerate(chain.steps)
        ])

        mitigation_text = "\n".join([
            f"  - {m.get('action', 'Unknown action')} (Effectiveness: {m.get('effectiveness', 0):.0%})"
            for m in mitigations
        ]) if mitigations else "  No known mitigations found."

        prompt = (
            f"You are an enterprise IT analyst providing an explainable root-cause analysis.\n\n"
            f"Query: {chain.query}\n\n"
            f"Causal Chain (from symbolic reasoning):\n{chain_text}\n\n"
            f"Known Mitigations:\n{mitigation_text}\n\n"
            f"Write a clear, human-readable explanation that:\n"
            f"1. Summarizes WHY the incident happened in plain language\n"
            f"2. Lists each causal step with its confidence level\n"
            f"3. Recommends mitigations in order of effectiveness\n"
            f"4. Notes any uncertainty in the reasoning chain"
        )

        narrative = await self.llm.generate(prompt)

        return {
            "query": chain.query,
            "reasoning_chain": chain.steps,
            "mitigations": mitigations,
            "narrative": narrative,
            "confidence": chain.confidence,
            "facts_used_count": len(chain.facts_used),
            "traceable": True  # Every claim traces back to a fact
        }
