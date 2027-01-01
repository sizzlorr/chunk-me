/** @type {import('dependency-cruiser').IConfiguration} */
module.exports = {
  forbidden: [
    {
      name: "no-circular",
      severity: "error",
      comment: "Prevent circular dependencies across frontend/src/.",
      from: {},
      to: {
        circular: true,
      },
    },
    {
      name: "api-is-leaf",
      severity: "error",
      comment: "frontend/src/api/ must stay a leaf layer independent of components and utils.",
      from: {
        path: "^src/api/",
      },
      to: {
        path: "^src/(components|utils)/",
      },
    },
    {
      name: "utils-no-components",
      severity: "error",
      comment: "frontend/src/utils/ must not depend on React components.",
      from: {
        path: "^src/utils/",
      },
      to: {
        path: "^src/components/",
      },
    },
    {
      name: "ui-primitives-isolated",
      severity: "error",
      comment: "frontend/src/components/ui/ primitives stay independent of API and feature panes.",
      from: {
        path: "^src/components/ui/",
      },
      to: {
        path: "^src/(api|components/(?!ui/))",
      },
    },
    {
      name: "no-results-in-workbench-panes",
      severity: "error",
      comment: "Workbench panes must not import from results/.",
      from: {
        path: "^src/components/(left-pane|center-pane|right-pane|presets)/",
      },
      to: {
        path: "^src/components/results/",
      },
    },
    {
      name: "no-workbench-panes-in-results",
      severity: "error",
      comment: "results/ must not import from workbench panes or presets.",
      from: {
        path: "^src/components/results/",
      },
      to: {
        path: "^src/components/(left-pane|center-pane|right-pane|presets)/",
      },
    },
    {
      name: "no-right-pane-in-other-panes",
      severity: "error",
      comment: "left-pane, center-pane, and presets must not import from right-pane.",
      from: {
        path: "^src/components/(left-pane|center-pane|presets)/",
      },
      to: {
        path: "^src/components/right-pane/",
      },
    },
    {
      name: "no-other-panes-in-right-pane",
      severity: "error",
      comment: "right-pane must not import from left-pane, center-pane, or presets.",
      from: {
        path: "^src/components/right-pane/",
      },
      to: {
        path: "^src/components/(left-pane|center-pane|presets)/",
      },
    },
  ],
  options: {
    doNotFollow: {
      path: "node_modules",
    },
    tsPreCompilationDeps: true,
    tsConfig: {
      fileName: "tsconfig.json",
    },
    enhancedResolveOptions: {
      exportsFields: ["exports"],
      conditionNames: ["import", "require", "node", "default", "types"],
      mainFields: ["module", "main", "types", "typings"],
    },
  },
};
