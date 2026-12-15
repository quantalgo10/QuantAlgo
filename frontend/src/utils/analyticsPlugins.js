/**
 * 🚀 ANALYTICS PLUGIN SYSTEM
 * Future-proof architecture for adding analytics modules without code changes
 */

const plugins = new Map();

export class AnalyticsPlugin {
  constructor(name, config = {}) {
    this.name = name;
    this.config = config;
    this.enabled = true;
    this.hooks = {};
  }

  // Register lifecycle hooks
  on(event, handler) {
    if (!this.hooks[event]) this.hooks[event] = [];
    this.hooks[event].push(handler);
  }

  // Trigger hook
  async trigger(event, data) {
    if (!this.hooks[event]) return data;
    
    let result = data;
    for (const handler of this.hooks[event]) {
      result = await handler(result);
    }
    return result;
  }

  enable() { this.enabled = true; }
  disable() { this.enabled = false; }
}

// Plugin Manager
export const AnalyticsPluginManager = {
  register(plugin) {
    if (!(plugin instanceof AnalyticsPlugin)) {
      throw new Error('Invalid plugin: must extend AnalyticsPlugin');
    }
    plugins.set(plugin.name, plugin);
    console.log(`✅ Plugin registered: ${plugin.name}`);
  },

  unregister(name) {
    plugins.delete(name);
    console.log(`🗑️ Plugin unregistered: ${name}`);
  },

  get(name) {
    return plugins.get(name);
  },

  getAll() {
    return Array.from(plugins.values()).filter(p => p.enabled);
  },

  async runHook(event, data) {
    const results = [];
    for (const plugin of this.getAll()) {
      if (plugin.hooks[event]) {
        const result = await plugin.trigger(event, data);
        results.push({ plugin: plugin.name, result });
      }
    }
    return results;
  }
};

// ========================================
// BUILT-IN PLUGINS
// ========================================

/**
 * Error Intelligence Plugin
 * Auto-generates fix suggestions for common errors
 */
export class ErrorIntelligencePlugin extends AnalyticsPlugin {
  constructor() {
    super('error-intelligence', {
      autoFixEnabled: true,
      riskThreshold: 'MEDIUM'
    });

    // Hook into error detection
    this.on('error:detected', async (error) => {
      const fix = this.generateFix(error);
      if (fix && this.config.autoFixEnabled && fix.risk === 'LOW_RISK') {
        console.log(`🔧 Auto-fix available for: ${error.pattern_name}`);
        return { ...error, suggestedFix: fix };
      }
      return error;
    });
  }

  generateFix(error) {
    // Same logic as AnalyticsDetails.jsx
    const pattern = error.pattern_name?.toLowerCase() || '';
    
    if (pattern.includes('websocket') || pattern.includes('connection')) {
      return {
        file: 'backend/src/services/websocket_manager.py',
        line: 145,
        description: 'Add exponential backoff retry strategy',
        risk: 'LOW_RISK'
      };
    }
    
    if (pattern.includes('redis') || pattern.includes('cache')) {
      return {
        file: 'backend/src/config/redis_config.py',
        line: 28,
        description: 'Optimize connection pool settings',
        risk: 'LOW_RISK'
      };
    }
    
    return null;
  }
}

/**
 * Performance Monitoring Plugin
 * Tracks key performance metrics over time
 */
export class PerformanceMonitoringPlugin extends AnalyticsPlugin {
  constructor() {
    super('performance-monitoring', {
      alertThreshold: 80, // Alert if health < 80%
      checkInterval: 30000 // 30s
    });

    this.metrics = [];

    this.on('metrics:collected', async (data) => {
      this.metrics.push({
        timestamp: Date.now(),
        healthScore: data.healthScore,
        orderSuccessRate: data.systemHealth?.order_success_rate
      });

      // Keep last 100 metrics only
      if (this.metrics.length > 100) {
        this.metrics.shift();
      }

      // Alert if health drops
      if (data.healthScore < this.config.alertThreshold) {
        console.warn(`⚠️ Health score dropped to ${data.healthScore}%`);
      }

      return data;
    });
  }

  getMetrics() {
    return this.metrics;
  }

  getAverageHealth() {
    if (this.metrics.length === 0) return 100;
    const sum = this.metrics.reduce((acc, m) => acc + m.healthScore, 0);
    return Math.round(sum / this.metrics.length);
  }
}

// ========================================
// AUTO-REGISTER BUILT-IN PLUGINS
// ========================================
AnalyticsPluginManager.register(new ErrorIntelligencePlugin());
AnalyticsPluginManager.register(new PerformanceMonitoringPlugin());

export default AnalyticsPluginManager;
