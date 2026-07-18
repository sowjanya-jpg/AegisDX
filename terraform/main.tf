terraform {
  required_version = ">= 1.5.0"
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.23.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.11.0"
    }
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config" # Assumes local Kubernetes cluster config is active
}

provider "helm" {
  kubernetes {
    config_path = "~/.kube/config"
  }
}

# --- Namespaces ---
resource "kubernetes_namespace" "dev" {
  metadata {
    name = "aegisdx-dev"
    labels = {
      environment = "dev"
      project     = "aegisdx"
    }
  }
}

resource "kubernetes_namespace" "staging" {
  metadata {
    name = "aegisdx-staging"
    labels = {
      environment = "staging"
      project     = "aegisdx"
    }
  }
}

resource "kubernetes_namespace" "argocd" {
  metadata {
    name = "argocd"
  }
}

resource "kubernetes_namespace" "observability" {
  metadata {
    name = "observability"
  }
}

# --- Helm Releases ---

# 1. ArgoCD GitOps Operator
resource "helm_release" "argocd" {
  name       = "argo-cd"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argo-cd"
  version    = "5.46.7"
  namespace  = kubernetes_namespace.argocd.metadata[0].name

  set {
    name  = "server.service.type"
    value = "ClusterIP"
  }

  set {
    name  = "configs.params.server\\.insecure"
    value = "true"
  }
}

# 2. Prometheus & Grafana Observability Stack
resource "helm_release" "prometheus_stack" {
  name       = "kube-prometheus-stack"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "kube-prometheus-stack"
  version    = "51.2.0"
  namespace  = kubernetes_namespace.observability.metadata[0].name

  set {
    name  = "grafana.adminPassword"
    value = "admin-strong-pass-2026"
  }

  set {
    name  = "prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues"
    value = "false"
  }

  set {
    name  = "prometheus.prometheusSpec.podMonitorSelectorNilUsesHelmValues"
    value = "false"
  }
}

# --- Secrets ---
resource "kubernetes_secret" "database_credentials" {
  metadata {
    name      = "database-credentials"
    namespace = kubernetes_namespace.dev.metadata[0].name
  }

  data = {
    neo4j-password = "neo4j-secure-auth-token-2026"
    api-key        = "aegisdx-integration-fabric-secret-key"
  }

  type = "Opaque"
}
