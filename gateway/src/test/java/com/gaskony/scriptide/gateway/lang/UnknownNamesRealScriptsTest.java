package com.gaskony.scriptide.gateway.lang;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * The unknown-name check, run over REAL scripts rather than invented ones.
 *
 * <p>The invented cases in {@link UnknownNamesTest} say what the rule is. This
 * says whether the rule survives contact with the estate's own code, which is
 * the only question that matters for a check whose whole risk is marking
 * working code. Every script in the corpus is expected to come back with
 * NOTHING reported, because all of it runs.</p>
 *
 * <p>The corpus is {@code src/test/resources/real-scripts}: the project library,
 * timer and Web Dev scripts of two public Apache-2.0 projects,
 * Gaskony-Ignition/demo-alarms (commit 92d42a4) and Gaskony-Ignition/demo-3d-cad
 * (commit ec2d5f3), unchanged. {@code SI_REAL_SCRIPTS} points it at another
 * directory instead.</p>
 */
class UnknownNamesRealScriptsTest {

    /** The directory of scripts both real-scripts tests read. */
    static Path corpusDir() {
        String other = System.getenv("SI_REAL_SCRIPTS");
        if (other != null && !other.isBlank()) {
            return Path.of(other);
        }
        try {
            return Path.of(UnknownNamesRealScriptsTest.class.getResource("/real-scripts").toURI());
        } catch (URISyntaxException e) {
            throw new IllegalStateException(e);
        }
    }

    /**
     * Every script in the corpus. A missing or empty folder fails the test that asked: with nothing to
     * read, every assertion about "each script" passes and proves nothing.
     */
    static List<Path> corpusFiles() throws IOException {
        Path dir = corpusDir();
        assertThat(dir).as("the corpus folder").isDirectory();
        try (Stream<Path> files = Files.list(dir)) {
            List<Path> scripts = files.filter(Files::isRegularFile).sorted().toList();
            assertThat(scripts).as("scripts in " + dir).isNotEmpty();
            return scripts;
        }
    }

    @Test
    @DisplayName("reports nothing in any script that actually runs on the gateway")
    void findsNoFalsePositivesInRealCode() throws IOException {
        List<Path> scripts = corpusFiles();
        List<String> complaints = new ArrayList<>();
        int checked = 0;
        // The script-library roots the gateway provides, taken from the dumped
        // file names (`<Project>__ignition_script-python_<Root>_<rest>__...`).
        // Supplied the way the language server supplies them, so this measures
        // what a user actually sees rather than the raw rule.
        java.util.Set<String> roots = new java.util.HashSet<>();
        for (Path file : scripts) {
            String name = file.getFileName().toString();
            int marker = name.indexOf("ignition_script-python_");
            if (marker < 0) {
                continue;
            }
            String rest = name.substring(marker + "ignition_script-python_".length());
            int cut = rest.indexOf('_');
            roots.add(cut < 0 ? rest : rest.substring(0, cut));
        }
        for (Path file : scripts) {
            ModuleSymbols parsed = ModuleSymbols.parse(file.getFileName().toString(),
                Files.readString(file));
            // All of it runs, so a script this parser rejects is a fault to see, not one to step over.
            assertThat(parsed.syntaxError()).as("syntax error in " + file.getFileName()).isEmpty();
            checked++;
            for (UnknownNames.Unknown unknown
                    : UnknownNames.withoutProjectNames(parsed.unknownNames(), roots)) {
                complaints.add(file.getFileName() + ":" + unknown.line()
                    + " " + unknown.name());
            }
        }
        assertThat(checked).as("scripts checked").isEqualTo(scripts.size());
        assertThat(complaints)
            .as("names reported in code that runs — every one is a false positive")
            .isEmpty();
    }
}
