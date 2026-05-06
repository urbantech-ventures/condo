/**
 * .condo Desktop Client - Renderer utilities
 *
 * Shared between index.html (setup) and app.html (main shell).
 * Provides helper functions used by inline scripts.
 */

// Prevent default drag-and-drop behavior (dropping files into the window)
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => e.preventDefault());
