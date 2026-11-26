// Build the debug APK into dist/AshTrans-debug.apk
//   npm run build:debug
//   ASHTRANS_SERVER_URL=http://192.168.1.10:7860 npm run build:debug   (pre-fills the server address)
import { execSync } from "node:child_process";
import { copyFileSync, mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const env = { ...process.env };
env.ANDROID_HOME ||= join(homedir(), "Android", "Sdk");
env.JAVA_HOME ||= "/usr/lib/jvm/java-21-openjdk-amd64";

const run = (cmd, cwd) => execSync(cmd, { cwd, env, stdio: "inherit" });

if (env.ASHTRANS_SERVER_URL) {
  writeFileSync(
    join(root, "www", "config.js"),
    "// Build-time default server address (written by scripts/build-debug.mjs from ASHTRANS_SERVER_URL).\n" +
      `window.ASHTRANS_DEFAULT_SERVER = ${JSON.stringify(env.ASHTRANS_SERVER_URL)};\n`,
  );
}

run("npx cap sync android", root);
run(process.platform === "win32" ? "gradlew.bat assembleDebug" : "./gradlew assembleDebug", join(root, "android"));

mkdirSync(join(root, "dist"), { recursive: true });
const apk = join(root, "dist", "AshTrans-debug.apk");
copyFileSync(join(root, "android", "app", "build", "outputs", "apk", "debug", "app-debug.apk"), apk);
console.log(`\nAPK: ${apk}`);
