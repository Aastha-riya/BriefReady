export const pages = [
  "Workspace", "Dashboard", "Requirements", "Intelligence", "Evidence", "Clarification Studio",
  "Specification", "Project", "Projects", "Profile", "Settings", "Review",
].map((title) => ({ title, path: "/" + (title === "Workspace" ? "" : title.toLowerCase().replace(/ /g, "-")) }));
