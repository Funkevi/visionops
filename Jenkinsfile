// VisionOps CI/CD
//
// Jenkins needs: Docker on the agent, and these credentials:
//   registry-creds     username/password for the image registry
//   kubeconfig-staging secret file
//   kubeconfig-prod    secret file
// Set REGISTRY as a global env var or edit the default below.
pipeline {
  agent any

  options {
    timestamps()
    timeout(time: 60, unit: 'MINUTES')
    buildDiscarder(logRotator(numToKeepStr: '30'))
    disableConcurrentBuilds()
  }

  environment {
    REGISTRY  = "${env.REGISTRY ?: 'registry.example.com/visionops'}"
    TAG       = "${env.GIT_COMMIT ? env.GIT_COMMIT.take(12) : env.BUILD_NUMBER}"
    CHART     = 'deploy/helm/visionops'
    HELM_IMG  = 'alpine/helm:3.16.4'
  }

  stages {
    stage('Test') {
      parallel {
        stage('Worker') {
          agent { docker { image 'python:3.12-slim'; reuseNode true } }
          steps {
            dir('services/worker') {
              sh '''
                python -m venv /tmp/venv && . /tmp/venv/bin/activate
                pip install -q -r requirements-dev.txt
                pytest -q --junitxml=../../reports/worker.xml
              '''
            }
          }
        }
        stage('API') {
          agent { docker { image 'python:3.12-slim'; reuseNode true } }
          steps {
            dir('services/api') {
              sh '''
                python -m venv /tmp/venv && . /tmp/venv/bin/activate
                pip install -q -r requirements-dev.txt
                pytest -q --junitxml=../../reports/api.xml
              '''
            }
          }
        }
        stage('Dashboard') {
          agent { docker { image 'ghcr.io/cirruslabs/flutter:stable'; reuseNode true; args '-u root' } }
          steps {
            dir('dashboard') {
              sh 'flutter pub get && flutter analyze && flutter test'
            }
          }
        }
        stage('Helm lint') {
          steps {
            sh '''
              docker run --rm -v "$PWD:/w" -w /w ${HELM_IMG} lint ${CHART} \
                -f deploy/helm/values-staging.yaml
              docker run --rm -v "$PWD:/w" -w /w ${HELM_IMG} template ci ${CHART} \
                -f deploy/helm/values-prod.yaml > /dev/null
            '''
          }
        }
      }
      post { always { junit allowEmptyResults: true, testResults: 'reports/*.xml' } }
    }

    stage('Build images') {
      steps {
        sh '''
          docker build -t ${REGISTRY}/visionops-api:${TAG}       services/api
          docker build -t ${REGISTRY}/visionops-worker:${TAG}    services/worker
          docker build -t ${REGISTRY}/visionops-dashboard:${TAG} dashboard
        '''
      }
    }

    stage('Push images') {
      when { anyOf { branch 'main'; branch 'release/*' } }
      steps {
        withCredentials([usernamePassword(credentialsId: 'registry-creds',
                                          usernameVariable: 'REG_USER', passwordVariable: 'REG_PASS')]) {
          sh '''
            echo "$REG_PASS" | docker login "${REGISTRY%%/*}" -u "$REG_USER" --password-stdin
            for img in api worker dashboard; do docker push ${REGISTRY}/visionops-$img:${TAG}; done
          '''
        }
      }
    }

    stage('Deploy staging') {
      when { branch 'main' }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-staging', variable: 'KUBECONFIG_FILE')]) {
          sh '''
            docker run --rm -v "$PWD:/w" -w /w -v "$KUBECONFIG_FILE:/kube/config:ro" -e KUBECONFIG=/kube/config \
              ${HELM_IMG} upgrade --install visionops ${CHART} \
                --namespace visionops-staging --create-namespace \
                -f deploy/helm/values-staging.yaml \
                --set global.imageRegistry=${REGISTRY} --set global.imageTag=${TAG} \
                --atomic --wait --timeout 10m
            docker run --rm -v "$KUBECONFIG_FILE:/kube/config:ro" -e KUBECONFIG=/kube/config \
              ${HELM_IMG} test visionops --namespace visionops-staging --logs
          '''
        }
      }
    }

    stage('Approve production') {
      when { branch 'main' }
      steps {
        timeout(time: 1, unit: 'DAYS') {
          input message: "Deploy ${TAG} to production?", ok: 'Deploy'
        }
      }
    }

    stage('Deploy production') {
      when { branch 'main' }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-prod', variable: 'KUBECONFIG_FILE')]) {
          sh '''
            docker run --rm -v "$PWD:/w" -w /w -v "$KUBECONFIG_FILE:/kube/config:ro" -e KUBECONFIG=/kube/config \
              ${HELM_IMG} upgrade --install visionops ${CHART} \
                --namespace visionops --create-namespace \
                -f deploy/helm/values-prod.yaml \
                --set global.imageRegistry=${REGISTRY} --set global.imageTag=${TAG} \
                --atomic --wait --timeout 15m
            docker run --rm -v "$KUBECONFIG_FILE:/kube/config:ro" -e KUBECONFIG=/kube/config \
              ${HELM_IMG} test visionops --namespace visionops --logs
          '''
        }
      }
    }
  }

  post {
    always {
      sh 'docker image prune -f || true'
    }
  }
}
