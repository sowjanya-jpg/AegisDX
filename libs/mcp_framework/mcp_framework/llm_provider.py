"""
AegisDX LLM Provider Abstraction Layer.

Provides a pluggable interface for language model backends.
Uses a deterministic MockLLM for development/testing — swap via AEGISDX_LLM_PROVIDER env var.
"""
import os
import re
import json
import logging
from typing import Optional, Dict, Any, List
from abc import ABC, abstractmethod

logger = logging.getLogger("llm_provider")


class BaseLLM(ABC):
    """Abstract base class for all LLM providers."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        """Generate a completion from the LLM."""
        ...

    @abstractmethod
    async def generate_structured(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Dict[str, Any]:
        """Generate a JSON-structured completion from the LLM."""
        ...


class MockLLM(BaseLLM):
    """
    Deterministic mock LLM for development and testing.
    Pattern-matches on keywords in the prompt to return structured responses,
    enabling fully offline, reproducible agent behavior.
    """

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> str:
        prompt_lower = prompt.lower()

        # Goal decomposition responses
        if "decompose" in prompt_lower or "break down" in prompt_lower or "sub-tasks" in prompt_lower:
            return self._decompose_response(prompt_lower)

        # Root-cause analysis responses
        if "root cause" in prompt_lower or "root-cause" in prompt_lower or "hypothes" in prompt_lower:
            return self._rca_response(prompt_lower)

        # Simulation interpretation
        if "simulat" in prompt_lower or "projected" in prompt_lower or "what-if" in prompt_lower:
            return self._simulation_response(prompt_lower)

        # Response composition
        if "compose" in prompt_lower or "merge" in prompt_lower or "synthesize" in prompt_lower:
            return self._compose_response(prompt_lower)

        # Fallback
        return "I have analyzed the request. Based on the available data, the situation appears nominal. No critical issues detected."

    async def generate_structured(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
    ) -> Dict[str, Any]:
        prompt_lower = prompt.lower()

        # Sub-task decomposition
        if "decompose" in prompt_lower or "sub-tasks" in prompt_lower:
            tasks = []
            if any(kw in prompt_lower for kw in ["incident", "ticket", "ops", "outage", "alert"]):
                tasks.append({
                    "task_type": "OpsAnalysis",
                    "description": "Analyze current incidents and propose root-cause hypotheses",
                    "assigned_agent": "ops_agent"
                })
            if any(kw in prompt_lower for kw in ["simulat", "cost", "latency", "project", "what-if", "impact"]):
                tasks.append({
                    "task_type": "TwinSimulation",
                    "description": "Run simulation against the digital twin to project impact",
                    "assigned_agent": "twin_agent"
                })
            if any(kw in prompt_lower for kw in ["employee", "team", "hr", "staff", "workforce"]):
                tasks.append({
                    "task_type": "DataQuery",
                    "description": "Query employee and organizational data",
                    "assigned_agent": "ops_agent"
                })
            if any(kw in prompt_lower for kw in ["why", "cause", "knowledge", "explain", "reason", "root cause"]):
                tasks.append({
                    "task_type": "KnowledgeQuery",
                    "description": "Answer knowledge query using causal reasoning and graph retrieval",
                    "assigned_agent": "knowledge_agent"
                })
            if any(kw in prompt_lower for kw in ["security", "threat", "vulnerability", "attack", "red-team", "exploit"]):
                tasks.append({
                    "task_type": "SecurityScan",
                    "description": "Evaluate security posture and detect predictive threats",
                    "assigned_agent": "security_agent"
                })
            if any(kw in prompt_lower for kw in ["carbon", "emission", "greenhouse", "esg", "sustainability", "pue"]):
                tasks.append({
                    "task_type": "EsgAnalysis",
                    "description": "Evaluate carbon footprint and environmental metrics impact",
                    "assigned_agent": "sustainability_agent"
                })
            # If nothing matched, default to both agents
            if not tasks:
                tasks = [
                    {
                        "task_type": "OpsAnalysis",
                        "description": "General operational analysis",
                        "assigned_agent": "ops_agent"
                    },
                    {
                        "task_type": "TwinSimulation",
                        "description": "General simulation projection",
                        "assigned_agent": "twin_agent"
                    }
                ]
            return {"sub_tasks": tasks}

        # Default structured response
        return {"result": "Analysis complete", "confidence": 0.85}

    def _decompose_response(self, prompt: str) -> str:
        return json.dumps({
            "sub_tasks": [
                {"task_type": "OpsAnalysis", "description": "Analyze incidents", "assigned_agent": "ops_agent"},
                {"task_type": "TwinSimulation", "description": "Run impact simulation", "assigned_agent": "twin_agent"}
            ]
        })

    def _rca_response(self, prompt: str) -> str:
        return (
            "Based on the incident patterns observed:\n"
            "1. **Primary Hypothesis**: Network latency spike caused cascading timeouts in the Kafka consumer group. "
            "Confidence: 0.82.\n"
            "2. **Secondary Hypothesis**: Resource contention on the database connection pool under peak load. "
            "Confidence: 0.65.\n"
            "Recommendation: Investigate Kafka consumer lag metrics and connection pool saturation."
        )

    def _simulation_response(self, prompt: str) -> str:
        return (
            "Simulation analysis complete:\n"
            "- Projected additional hours lost: 4.0\n"
            "- Projected cost impact: $645.00\n"
            "- Most affected department: Security Operations ($375.00)\n"
            "- Recommendation: Prioritize latency reduction in ITSM processing pipeline."
        )

    def _compose_response(self, prompt: str) -> str:
        return (
            "Synthesized analysis from multiple specialist agents:\n"
            "The current operational posture shows 2 active incidents with a combined projected "
            "cost impact of $645 if latency degrades by 50%. The primary root cause hypothesis "
            "points to Kafka consumer lag. Recommended actions: (1) Scale Kafka consumer group, "
            "(2) Review connection pool limits, (3) Implement circuit breaker pattern."
        )


class OpenAILLM(BaseLLM):
    """OpenAI API wrapper (stub — requires openai package and API key)."""

    def __init__(self, model: str = "gpt-4o", api_key: Optional[str] = None):
        self.model = model
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")

    async def generate(self, prompt: str, system_prompt: Optional[str] = None, temperature: float = 0.7, max_tokens: int = 2048) -> str:
        try:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=self.api_key)
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})
            response = await client.chat.completions.create(model=self.model, messages=messages, temperature=temperature, max_tokens=max_tokens)
            return response.choices[0].message.content
        except ImportError:
            logger.error("openai package not installed. Install with: pip install openai")
            raise
        except Exception as e:
            logger.error(f"OpenAI API call failed: {e}")
            raise

    async def generate_structured(self, prompt: str, system_prompt: Optional[str] = None, temperature: float = 0.0) -> Dict[str, Any]:
        raw = await self.generate(prompt, system_prompt=system_prompt or "Respond with valid JSON only.", temperature=temperature)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown code blocks
            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
            if match:
                return json.loads(match.group(1))
            return {"raw_response": raw}


class AnthropicLLM(BaseLLM):
    """Anthropic API wrapper (stub — requires anthropic package and API key)."""

    def __init__(self, model: str = "claude-sonnet-4-20250514", api_key: Optional[str] = None):
        self.model = model
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")

    async def generate(self, prompt: str, system_prompt: Optional[str] = None, temperature: float = 0.7, max_tokens: int = 2048) -> str:
        try:
            from anthropic import AsyncAnthropic
            client = AsyncAnthropic(api_key=self.api_key)
            response = await client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system_prompt or "You are a helpful enterprise AI assistant.",
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text
        except ImportError:
            logger.error("anthropic package not installed. Install with: pip install anthropic")
            raise

    async def generate_structured(self, prompt: str, system_prompt: Optional[str] = None, temperature: float = 0.0) -> Dict[str, Any]:
        raw = await self.generate(prompt, system_prompt=system_prompt or "Respond with valid JSON only.", temperature=temperature)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
            if match:
                return json.loads(match.group(1))
            return {"raw_response": raw}


# --- Factory ---

_PROVIDERS = {
    "mock": MockLLM,
    "openai": OpenAILLM,
    "anthropic": AnthropicLLM,
}


def get_llm(provider: Optional[str] = None) -> BaseLLM:
    """
    Factory function to get an LLM instance.
    Reads from AEGISDX_LLM_PROVIDER env var if no provider is specified.
    Defaults to 'mock' for safe, offline development.
    """
    provider = provider or os.getenv("AEGISDX_LLM_PROVIDER", "mock")
    provider = provider.lower()

    if provider not in _PROVIDERS:
        logger.warning(f"Unknown LLM provider '{provider}'. Falling back to 'mock'.")
        provider = "mock"

    logger.info(f"Initializing LLM provider: {provider}")
    return _PROVIDERS[provider]()
