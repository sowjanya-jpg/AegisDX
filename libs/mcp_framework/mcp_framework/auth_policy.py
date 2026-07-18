"""
AegisDX Zero-Trust Authentication and OPA (Policy-as-Code) Authorization Engine.

Provides JSON Web Token (JWT) verification, role assignment, and Rego-like
policy evaluation for attribute-based and role-based access control.
Architecture: §4 Module 4, §5 Security.
"""
import time
import jwt
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger("auth_policy")
JWT_SECRET = "secure-jwt-secret-aegisdx-2026-high-entropy"
JWT_ALGORITHM = "HS256"

# Declarative OPA rules (JSON representation of Rego policies)
DEFAULT_OPA_POLICIES = {
    "policies": [
        {
            "id": "admin-all-access",
            "effect": "allow",
            "conditions": {
                "role": "Admin"
            }
        },
        {
            "id": "itsm-read-it-department",
            "effect": "allow",
            "conditions": {
                "role": "Engineer",
                "department": "IT",
                "action": "read",
                "resource": "itsm"
            }
        },
        {
            "id": "billing-read-billing-department",
            "effect": "allow",
            "conditions": {
                "role": "Engineer",
                "department": "Billing",
                "action": "read",
                "resource": "billing"
            }
        },
        {
            "id": "auditor-read-all",
            "effect": "allow",
            "conditions": {
                "role": "Auditor",
                "action": "read"
            }
        }
    ]
}


class OPAPolicyEngine:
    """Simulated OPA client evaluating Rego-like access policies."""

    def __init__(self, policies: Optional[Dict[str, Any]] = None):
        self.policies = policies or DEFAULT_OPA_POLICIES

    def evaluate(self, claims: Dict[str, Any], action: str, resource: str) -> bool:
        """
        Evaluate if user claims are authorized to perform action on resource.
        Returns: True (allowed), False (denied)
        """
        user_role = claims.get("role", "None")
        user_dept = claims.get("department", "None")

        for policy in self.policies.get("policies", []):
            conds = policy["conditions"]
            match = True

            # Match role
            if "role" in conds and conds["role"] != user_role:
                match = False
            
            # Match department
            if match and "department" in conds and conds["department"] != user_dept:
                match = False

            # Match action
            if match and "action" in conds and conds["action"] != action:
                match = False

            # Match resource
            if match and "resource" in conds and conds["resource"] != resource:
                match = False

            if match:
                return policy["effect"] == "allow"

        return False


# --- Token Management Helper ---

def create_jwt_token(username: str, role: str, department: str, expires_in: int = 3600) -> str:
    """Generate a JWT token signed with HMAC SHA-256."""
    payload = {
        "sub": username,
        "role": role,
        "department": department,
        "exp": time.time() + expires_in,
        "iat": time.time()
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_and_verify_token(token: str) -> Dict[str, Any]:
    """Decode and verify token claims. Raises jwt.PyJWTError on failure."""
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
