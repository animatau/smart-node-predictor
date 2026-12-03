# Smart Node Predictor

A Blender add-on that predicts your next Shader Editor node based on context and personal workflow habits, with one-click PBR macros and batch texture material setup.

## Features

- **Floating Suggestion Bar**: Context-aware node suggestions, quick macros, and custom favorites in the Shader Editor (can be toggled on/off anytime from the N-panel)
- **Usage Habit Learning**: Adapts node suggestions based on the connections you make most frequently
- **One-Click Macros**: Quickly create clean, neatly aligned PBR, Normal, Bump, Metallic, AO, and packed M/B map setups without nodes spawning far off-screen
- **Auto-Heal Delete**: Deleting a node (`X` / `Del`) automatically reconnects its upstream and downstream neighbors
- **Batch Auto-Material & Debugger**: Auto-match texture folders to all materials on an object and toggle individual map types globally or per material

## Installation

1. Download `smart_node_predictor_v1.0.0.zip` (or zip the `smart_node_predictor` folder)
2. Open Blender (`4.0+` / `5.x`) and go to `Edit > Preferences > Add-ons`
3. Click **Install from Disk...** from the top-right menu and select the `.zip` file
4. Enable **Smart Node Predictor**

## How to Use

1. Open the **Shader Editor** in Blender
2. Press `N` and open the **Smart Predictor** tab to toggle the floating bar, manage favorites, or run batch material setup
3. Select any node in your node tree and click a suggested node or macro in the top floating bar to insert and connect it cleanly
4. Press `Ctrl + Alt + T` with a Principled BSDF selected for quick multi-texture import

## Compatibility

- Requires Blender 4.0 or newer (tested on Blender 4.x & 5.2)

## About the Developer

Made by Animatau. Follow me for more time-saving Blender tools and updates!

[Social Media](https://linktr.ee/animatau_)
