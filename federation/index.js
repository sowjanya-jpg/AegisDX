const { ApolloGateway, IntrospectAndCompose, RemoteGraphQLDataSource } = require('@apollo/gateway');
const { ApolloServer } = require('@apollo/server');
const { expressMiddleware } = require('@apollo/server/express4');
const express = require('express');
const cors = require('cors');
const dotenv = require('dotenv');

dotenv.config();

const port = process.env.PORT || 4000;

// Subgraph configurations
const itsmUrl = process.env.ITSM_SUBGRAPH_URL || 'http://localhost:8001/graphql';
const hrisUrl = process.env.HRIS_SUBGRAPH_URL || 'http://localhost:8002/graphql';
const billingUrl = process.env.BILLING_SUBGRAPH_URL || 'http://localhost:8003/graphql';

console.log(`Configuring subgraphs:`);
console.log(`- ITSM: ${itsmUrl}`);
console.log(`- HRIS: ${hrisUrl}`);
console.log(`- Billing: ${billingUrl}`);

// Build Remote Data Source to forward headers (auth, rate limits)
class AuthenticatedDataSource extends RemoteGraphQLDataSource {
  willSendRequest({ request, context }) {
    if (context.headers) {
      if (context.headers['authorization']) {
        request.http.headers.set('authorization', context.headers['authorization']);
      }
      if (context.headers['api-key']) {
        request.http.headers.set('api-key', context.headers['api-key']);
      }
    }
  }
}

// Initialize Apollo Gateway
const gateway = new ApolloGateway({
  supergraphSdl: new IntrospectAndCompose({
    subgraphs: [
      { name: 'itsm', url: itsmUrl },
      { name: 'hris', url: hrisUrl },
      { name: 'billing', url: billingUrl }
    ],
    pollIntervalInMs: 10000 // Poll subgraphs for schema changes
  }),
  buildService({ name, url }) {
    return new AuthenticatedDataSource({ url });
  }
});

// Custom query depth limit plugin to protect backend from DoS/complex queries
const maxDepth = 5;
const depthLimitPlugin = {
  async requestDidStart() {
    return {
      async didResolveOperation({ document }) {
        const calculateDepth = (node) => {
          if (!node) return 0;
          if (node.selectionSet) {
            let max = 0;
            for (const selection of node.selectionSet.selections) {
              max = Math.max(max, calculateDepth(selection));
            }
            return 1 + max;
          }
          return 0;
        };
        
        let depth = 0;
        for (const definition of document.definitions) {
          if (definition.kind === 'OperationDefinition') {
            depth = Math.max(depth, calculateDepth(definition));
          }
        }
        
        if (depth > maxDepth) {
          throw new Error(`Query validation failed: Query depth of ${depth} exceeds limit of ${maxDepth}.`);
        }
      }
    };
  }
};

async function startServer() {
  const app = express();
  
  const server = new ApolloServer({
    gateway,
    plugins: [depthLimitPlugin]
  });

  await server.start();

  app.use(cors());
  app.use(express.json());

  app.use(
    '/graphql',
    expressMiddleware(server, {
      context: async ({ req }) => ({
        headers: req.headers
      })
    })
  );

  // Health check endpoint
  app.get('/health', (req, res) => {
    res.json({ status: 'healthy', gateway: 'online' });
  });

  app.listen(port, () => {
    console.log(`AegisDX Federated Gateway is running on http://localhost:${port}/graphql`);
  });
}

startServer().catch((err) => {
  console.error('Failed to start Apollo Federation Gateway:', err);
  process.exit(1);
});
