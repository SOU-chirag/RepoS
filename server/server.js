require("dotenv").config({ path: require("path").resolve(__dirname, "..", ".env") });
const { createApp } = require("./app");

const port = Number(process.env.PORT || 3000);
createApp().listen(port, () => {
  console.log(`RepoLens gateway on http://localhost:${port}  ->  Python engine ${process.env.ENGINE_URL || "http://127.0.0.1:8000"}`);
});
