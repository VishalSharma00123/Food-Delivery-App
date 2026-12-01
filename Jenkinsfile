// CI/CD for the food-delivery stack on local minikube.
// Jenkins runs on this Mac (needs: docker, kubectl, minikube on the Jenkins user's PATH).
pipeline {
  agent any
  options { timestamps(); disableConcurrentBuilds(); timeout(time: 30, unit: 'MINUTES') }
  environment {
    TAG = "${env.BUILD_NUMBER}"
    AGENT_URL = 'http://localhost:8090'   // incident-agent (uvicorn agent.api:app --port 8090)
    BACKEND = 'api-gateway auth-service restaurant-service order-service payment-service notification-service user-service'
  }
  stages {
    stage('Build images') {
      steps {
        // build straight into minikube's Docker daemon so no registry is needed
        sh '''
          eval $(minikube docker-env)
          for s in $BACKEND; do
            dir=$s; [ "$s" = "restaurant-service" ] && dir=restaurent-service   # folder is misspelled
            docker build -q -t food-delivery/$s:$TAG -f food-delivery-backend/$dir/Dockerfile food-delivery-backend &
          done
          docker build -q -t food-delivery/frontend:$TAG food-delivery-frontend &
          wait
        '''
      }
    }
    stage('Deploy') {
      steps {
        sh '''
          kubectl apply -f k8s/secrets-and-config.yaml
          for s in $BACKEND frontend; do
            kubectl set image deployment/$s $s=food-delivery/$s:$TAG   # new revision => `rollout undo` works
          done
        '''
      }
    }
    stage('Verify rollout') {
      steps {
        sh 'for s in $BACKEND frontend; do kubectl rollout status deployment/$s --timeout=180s; done'
      }
    }
  }
  post {
    failure {
      // hand the failure to the AI on-call agent (diagnose + propose fix, human approves)
      sh '''curl -s -m 10 -XPOST $AGENT_URL/webhook/jenkins -H 'content-type: application/json' \
            -d "{\\"job\\":\\"$JOB_NAME\\",\\"build\\":$BUILD_NUMBER}" || true'''
    }
  }
}
