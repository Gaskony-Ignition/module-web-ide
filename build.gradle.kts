plugins {
    base
    id("io.ia.sdk.modl") version "0.5.0"
    id("com.github.spotbugs") version "6.5.13" apply false
    id("org.owasp.dependencycheck") version "13.0.0" apply false
}

// ── OWASP Dependency Check ──────────────────────────────────────────────────
apply(plugin = "org.owasp.dependencycheck")
configure<org.owasp.dependencycheck.gradle.extension.DependencyCheckExtension> {
    failBuildOnCVSS = 7.0f
    formats = listOf("HTML", "JSON")
    analyzers.assemblyEnabled = false
}

version = "2.1.1"
group = "com.gaskony"

allprojects {
    version = rootProject.version
    group = "com.gaskony"
}

// Two files per release from the same code and jars. The default build is the Ignition 8.3 file; -Ptarget2027 builds
// the Ignition 2027 file (-Ptarget2027=false does not). A gateway refuses a module whose required version is another major.
val target2027 = providers.gradleProperty("target2027").map { it != "false" }.getOrElse(false)

ignitionModule {
    fileName.set("WebIDE-${project.version}" + (if (target2027) "-ignition2027" else ""))
    name.set("Web IDE")
    id.set("com.gaskony.scriptide")
    moduleVersion.set(project.version.toString())
    moduleDescription.set(
        "A browser-based Jython IDE for Ignition, served straight from the Gateway: " +
            "edit Project Library and Gateway event scripts with completions taken from the " +
            "running gateway, live error checking, project-wide navigation, and a script " +
            "console that runs on the Gateway."
    )
    requiredIgnitionVersion.set(if (target2027) "2027.2.0" else "8.3.0")
    freeModule.set(true)

    // Gateway-scope only — the IDE is a standalone browser SPA, not a Designer
    // workspace, so no ":designer" project or scope exists.
    projectScopes.putAll(mapOf(
        ":gateway" to "G",
        ":common" to "GD"
    ))

    hooks.putAll(mapOf(
        "com.gaskony.scriptide.gateway.ScriptIdeModuleHook" to "G"
    ))

    // Auto-skips signing when the keystore is absent (e.g. a contributor build).
    // Set ignition.signing.keystoreFile in gradle.properties to sign locally.
    val keystoreFilePath = (findProperty("ignition.signing.keystoreFile") as? String) ?: ""
    skipModlSigning.set(keystoreFilePath.isBlank() || !file(keystoreFilePath).exists())
}

// ── Static analysis ──────────────────────────────────────────────────────────
subprojects {
    plugins.withType<JavaPlugin> {
        apply(plugin = "checkstyle")
        apply(plugin = "com.github.spotbugs")

        // Sources and tests are UTF-8 whatever the host's locale: under a POSIX locale javac read them in
        // ASCII and two tests with non-ASCII literals failed (TextDocumentTest, RunOutputRouterTest).
        tasks.withType<JavaCompile>().configureEach { options.encoding = "UTF-8" }
        tasks.withType<Test>().configureEach { systemProperty("file.encoding", "UTF-8") }

        configure<CheckstyleExtension> {
            toolVersion = "14.4.0"
            configFile = rootProject.file("config/checkstyle/checkstyle.xml")
            isIgnoreFailures = false
            // The config reports at "warning" severity, which never fails a build
            // on its own; zero tolerated warnings makes isIgnoreFailures bite.
            maxWarnings = 0
        }

        // Checkstyle 11+ runs only on Java 21+. Only the Checkstyle worker uses this
        // toolchain; compilation and the shipped bytecode stay on the Java 17 toolchain.
        val checkstyleLauncher = the<JavaToolchainService>().launcherFor {
            languageVersion.set(JavaLanguageVersion.of(21))
        }
        tasks.withType<Checkstyle>().configureEach {
            javaLauncher.set(checkstyleLauncher)
        }

        configure<com.github.spotbugs.snom.SpotBugsExtension> {
            ignoreFailures.set(false)
            effort.set(com.github.spotbugs.snom.Effort.MAX)
            reportLevel.set(com.github.spotbugs.snom.Confidence.MEDIUM)
            excludeFilter.set(rootProject.file("config/spotbugs/exclude.xml"))
        }

        tasks.matching { it.name == "spotbugsTest" }.configureEach {
            enabled = false
        }
    }
}

// The packaging guard needs the built .modl, so it is not part of :gateway:test.
tasks.named("check") { dependsOn(":gateway:verifyPackaging") }

// ── Version sync ─────────────────────────────────────────────────────────────
tasks.register("syncVersion") {
    group = "versioning"
    description = "Syncs project.version to every file that embeds it"
    doLast {
        val ver = project.version.toString()
        fun sync(f: File, pattern: Regex, replacement: String) {
            if (!f.exists()) return
            val text = f.readText()
            val updated = text.replace(pattern, replacement)
            if (updated != text) { f.writeText(updated); logger.lifecycle("  synced ${f.name} -> $ver") }
        }
        sync(file("README.md"),
            Regex("""(?m)^\*\*Version\*\*:\s*[\d.]+"""), "**Version**: $ver")
        sync(file("README.md"),
            Regex("""WebIDE-[\d.]+\.modl"""), "WebIDE-$ver.modl")
        sync(file("CLAUDE.md"),
            Regex("""(?m)^\*\*Version\*\*:\s*[\d.]+"""), "**Version**: $ver")
        sync(file("CLAUDE.md"),
            Regex("""WebIDE-[\d.]+\.modl"""), "WebIDE-$ver.modl")
        sync(file("web/package.json"),
            Regex(""""version":\s*"[\d.]+""""), "\"version\": \"$ver\"")
        // The lockfile holds the version twice, both times straight after the package's own name; every
        // other "version" in it belongs to a dependency.
        sync(file("web/package-lock.json"),
            Regex("""(?<="name": "script-ide-web",\s{1,20}"version": ")[\d.]+"""), ver)
        logger.lifecycle("syncVersion: all files set to $ver")
    }
}

tasks.named("assembleModlStructure") {
    dependsOn("syncVersion")
}
