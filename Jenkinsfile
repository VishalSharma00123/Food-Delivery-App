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
          pids=""; names=""
          build() {  # name, dockerfile, context
            docker build -q -t food-delivery/$1:$TAG -f "$2" "$3" & pids="$pids $!"; names="$names $1"
          }
          for s in $BACKEND; do
            dir=$s; [ "$s" = "restaurant-service" ] && dir=restaurent-service   # folder is misspelled
            case $s in
              # these two Dockerfiles expect their own folder as build context
              # REPRO (feature/exp): wrong build context on purpose -> '"/src": not found'. Correct context: food-delivery-backend/$dir
              api-gateway|auth-service) build $s food-delivery-backend/$dir/Dockerfile food-delivery-backend ;;
              # the rest need food-delivery-backend/ (they copy common-rbac)
              *) build $s food-delivery-backend/$dir/Dockerfile food-delivery-backend ;;
            esac
          done
          build frontend food-delivery-frontend/Dockerfile food-delivery-frontend
          # plain `wait` ignores failures; wait on each PID so any failed build fails the stage
          fail=0; set -- $names
          for p in $pids; do wait $p || { echo "IMAGE BUILD FAILED: $1"; fail=1; }; shift; done
          exit $fail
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
