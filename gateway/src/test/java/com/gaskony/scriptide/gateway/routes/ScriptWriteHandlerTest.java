package com.gaskony.scriptide.gateway.routes;

import com.google.common.collect.ImmutableSet;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.inductiveautomation.ignition.common.ImmutableBytes;
import com.inductiveautomation.ignition.common.resourcecollection.ChangeOperation;
import com.inductiveautomation.ignition.common.resourcecollection.PushException;
import com.inductiveautomation.ignition.common.resourcecollection.Resource;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceBuilder;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceId;
import com.inductiveautomation.ignition.common.resourcecollection.ResourcePath;
import com.inductiveautomation.ignition.common.resourcecollection.ResourceSignature;
import com.inductiveautomation.ignition.common.resourcecollection.RuntimeResourceCollection;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.project.ProjectManager;
import com.inductiveautomation.ignition.gateway.resourcecollection.PushOperation;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.MethodSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;

import java.io.IOException;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * Writing a script this project does not hold: a create, the first save over an
 * inherited script, or a page saving to a path that was renamed or deleted under
 * it. Only the signature the page sent tells the last one from the other two.
 */
class ScriptWriteHandlerTest {

    private static final String PROJECT = "MyProject";
    private static final String PATH = "ignition/script-python/util/helpers";

    private ProjectManager projectManager;
    private RuntimeResourceCollection collection;
    private RequestContext req;
    private HttpServletResponse resp;

    @BeforeEach
    void setUp() throws IOException, PushException {
        projectManager = Mockito.mock(ProjectManager.class);
        collection = Mockito.mock(RuntimeResourceCollection.class);
        req = Mockito.mock(RequestContext.class, Mockito.RETURNS_DEEP_STUBS);
        resp = Mockito.mock(HttpServletResponse.class);
        when(projectManager.find(PROJECT)).thenReturn(Optional.of(collection));
        when(projectManager.isMutable(PROJECT)).thenReturn(true);
        when(projectManager.getResource(anyString(), any(ResourcePath.class))).thenReturn(Optional.empty());
        when(projectManager.push(any(PushOperation.class))).thenReturn(CompletableFuture.completedFuture(null));
        when(collection.getResource(any(ResourcePath.class))).thenReturn(Optional.empty());
        when(req.getParameter("project")).thenReturn(PROJECT);
        when(req.getParameter("path")).thenReturn(PATH);
        when(req.readBody()).thenReturn("{\"source\":\"x = 1\\n\",\"key\":\"code.py\"}");
    }

    private static ResourceSignature signature(String token) {
        return new ResourceSignature(new ResourceId(PROJECT, HandlerSupport.decodePath(PATH)),
            ImmutableBytes.ofString(token));
    }

    private void givenInherited(String token) {
        Resource parent = Mockito.mock(Resource.class);
        when(parent.getResourceSignature()).thenReturn(signature(token));
        // A real resource answers an empty set, never null; a bare mock answers null for Guava's type.
        when(parent.getDataKeys()).thenReturn(ImmutableSet.of());
        when(parent.isOverridable()).thenReturn(true);
        when(collection.getResource(any(ResourcePath.class))).thenReturn(Optional.of(parent));
    }

    private Object write(String ifMatch) throws IOException {
        HttpServletRequest raw = Mockito.mock(HttpServletRequest.class);
        when(raw.getHeader("If-Match")).thenReturn(ifMatch);
        when(req.getRequest()).thenReturn(raw);
        return new ScriptResourceRouteHandler(projectManager).write(req, resp);
    }

    @Test
    @DisplayName("a write carrying the signature of a script that is gone is a 404, never a create")
    void signedWriteToAGoneScriptIs404() throws IOException, PushException {
        Object body = write(signature("read").toString());

        verify(resp).setStatus(HttpServletResponse.SC_NOT_FOUND);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("renamed or deleted");
    }

    @Test
    @DisplayName("a write with no signature still creates the script")
    void unsignedWriteCreates() throws IOException, PushException {
        write(null);

        verify(projectManager).push(any(PushOperation.class));
    }

    @Test
    @DisplayName("the first save over an inherited script sends the parent's signature and creates the override")
    void inheritedWithItsOwnSignatureCreatesTheOverride() throws IOException, PushException {
        givenInherited("parent");

        write(signature("parent").toString());

        verify(projectManager).push(any(PushOperation.class));
    }

    @Test
    @DisplayName("an inherited script that changed since it was read is a 409")
    void inheritedThatMovedIs409() throws IOException, PushException {
        givenInherited("parent, saved again");

        write(signature("parent").toString());

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
    }

    @ParameterizedTest(name = "{0}")
    @ValueSource(strings = {PATH, "com.inductiveautomation.webdev/resources/page"})
    @DisplayName("a create with no signature and no key is refused when the name is inherited")
    void unsignedCreateOverAnInheritedNameIs409(String path) throws IOException, PushException {
        givenInherited("parent");
        when(req.getParameter("path")).thenReturn(path);
        when(req.readBody()).thenReturn("{\"source\":\"x = 1\\n\"}");

        Object body = write(null);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString())
            .contains("'" + HandlerSupport.decodePath(path).getPath() + "'", "inherited", "Refresh");
    }

    /** An inherited script the page did not know of: it sends the key and an empty signature. */
    private Object keyedCreateOver(String path, String key, String parentKey, String parentSource)
            throws IOException {
        Resource parent = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(path))
            .putData(parentKey, parentSource).build());
        Mockito.doReturn(signature("parent")).when(parent).getResourceSignature();
        when(collection.getResource(any(ResourcePath.class))).thenReturn(Optional.of(parent));
        when(req.getParameter("path")).thenReturn(path);
        when(req.readBody()).thenReturn("{\"source\":\"x = 1\\n\",\"key\":\"" + key + "\"}");
        return write("");
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource({"startup, onStartup.py", "shutdown, onShutdown.py", "update, onUpdate.py"})
    @DisplayName("a keyed create is refused when the inherited resource already holds that script")
    void keyedCreateOverAnInheritedScriptIs409(String type, String key) throws IOException, PushException {
        Object body = keyedCreateOver("ignition/" + type, key, key, "x = 0\n");

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("'" + type + "'", "inherited", "Refresh");
    }

    @ParameterizedTest(name = "the parent holds {0}")
    @CsvSource({"onStartup.py, ''", "other.py, x = 0"})
    @DisplayName("a keyed first script for an inherited Startup that holds none is still a create")
    void keyedCreateOverAnInheritedStartupWithNoScriptCreates(String parentKey, String parentSource)
            throws IOException, PushException {
        keyedCreateOver("ignition/startup", "onStartup.py", parentKey, parentSource);

        verify(projectManager).push(any(PushOperation.class));
    }

    @Test
    @DisplayName("Create it again on doPost.py is refused when the parent has since gained that endpoint with only doGet.py")
    void keyedCreateOverAnInheritedEndpointWithoutThatMethodIs409() throws IOException, PushException {
        Object body = keyedCreateOver("com.inductiveautomation.webdev/resources/page", "doPost.py", "doGet.py",
            "def doGet(request, session):\n\tpass");

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("'page'", "inherited", "Refresh");
    }

    @Test
    @DisplayName("a rename onto a script the parent does not let be overridden is refused, and deletes nothing")
    void renameOntoANonOverridableScriptIs409() throws IOException, PushException {
        Object body = renameOnto(false, "");

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("util/locked", "overridden");
    }

    @Test
    @DisplayName("a rename onto an inherited script is refused until that path is confirmed")
    void renameOntoAnInheritedScriptAsks() throws IOException, PushException {
        JsonObject body = (JsonObject) renameOnto(true, "");

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(body.getAsJsonArray("overrides").toString())
            .isEqualTo("[{\"path\":\"ignition/script-python/util/locked\",\"owner\":\"Parent\"}]");

        renameOnto(true, ",\"override\":[\"ignition/script-python/util/locked\"]");

        verify(projectManager).push(any(PushOperation.class));
    }

    @Test
    @DisplayName("a save of the project's own script, locked by the parent since, is refused before its signature is judged")
    void saveOfAnOwnScriptTheParentLockedIs409() throws IOException, PushException {
        ResourcePath path = HandlerSupport.decodePath(PATH);
        Resource held = Mockito.spy(Resource.newBuilder().setResourceCollectionName(PROJECT).setResourcePath(path)
            .putData("code.py", "x = 0\n").build());
        Mockito.doReturn(signature("read")).when(held).getResourceSignature();
        when(projectManager.getResource(PROJECT, path)).thenReturn(Optional.of(held));
        when(collection.getResource(path)).thenReturn(Optional.of(Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(path)
            .putData("code.py", "x = 0\n").setOverridable(false).build()));

        JsonObject body = (JsonObject) write(signature("anything").toString());

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(body.get("locked").getAsBoolean()).isTrue();
        assertThat(body.get("error").getAsString()).contains("overridden", "The gateway uses the parent's copy");
    }

    private Object renameOnto(boolean overridable, String override) throws IOException {
        ResourcePath to = HandlerSupport.decodePath("ignition/script-python/util/locked");
        Resource source = Mockito.spy(Resource.newBuilder().setResourceCollectionName(PROJECT)
            .setResourcePath(HandlerSupport.decodePath(PATH)).putData("code.py", "x = 1\n").build());
        Mockito.doReturn(signature("read")).when(source).getResourceSignature();
        when(projectManager.getResource(PROJECT, HandlerSupport.decodePath(PATH))).thenReturn(Optional.of(source));
        when(collection.getResource(to)).thenReturn(Optional.of(Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(to)
            .putData("code.py", "x = 0\n").setOverridable(overridable).build()));
        when(req.readBody()).thenReturn("{\"path\":\"" + PATH + "\",\"newPath\":\"" + HandlerSupport.encodePath(to)
            + "\",\"baseSignature\":" + new com.google.gson.JsonPrimitive(signature("read").toString()) + override + "}");
        HttpServletRequest raw = Mockito.mock(HttpServletRequest.class);
        when(req.getRequest()).thenReturn(raw);

        return new ScriptResourceRouteHandler(projectManager).rename(req, resp);
    }

    @Test
    @DisplayName("an override of a script the parent does not let be overridden is refused")
    void overrideOfANonOverridableScriptIs409() throws IOException, PushException {
        Resource parent = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(PATH))
            .putData("code.py", "x = 0\n").setOverridable(false).build());
        Mockito.doReturn(signature("parent")).when(parent).getResourceSignature();
        when(collection.getResource(any(ResourcePath.class))).thenReturn(Optional.of(parent));

        Object body = write(signature("parent").toString());

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("util/helpers", "overridden");
    }

    @Test
    @DisplayName("a text save keeps the hint scope the script has, not the platform's default")
    void textSaveKeepsTheHintScope() throws IOException, PushException {
        ResourcePath path = HandlerSupport.decodePath(PATH);
        Resource held = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName(PROJECT).setResourcePath(path)
            .putData("code.py", "x = 0\n").putAttribute("hintScope", 0).build());
        Mockito.doReturn(signature("read")).when(held).getResourceSignature();
        when(projectManager.getResource(PROJECT, path)).thenReturn(Optional.of(held));

        write(signature("read").toString());

        ArgumentCaptor<PushOperation> push = ArgumentCaptor.forClass(PushOperation.class);
        verify(projectManager).push(push.capture());
        Resource written = ChangeOperation.getResourceFromChange(
            (ChangeOperation) push.getValue().getChanges().get(0));
        assertThat(written.getAttribute("hintScope").map(Object::toString)).contains("0");
    }

    private Resource pushedOverride(String path, String key, Resource parent)
            throws IOException, PushException {
        when(req.getParameter("path")).thenReturn(path);
        when(req.readBody()).thenReturn("{\"source\":\"x = 1\\n\",\"key\":\"" + key + "\"}");
        Resource inherited = Mockito.spy(parent);
        Mockito.doReturn(signature("parent")).when(inherited).getResourceSignature();
        when(collection.getResource(HandlerSupport.decodePath(path))).thenReturn(Optional.of(inherited));

        write(signature("parent").toString());

        ArgumentCaptor<PushOperation> push = ArgumentCaptor.forClass(PushOperation.class);
        verify(projectManager).push(push.capture());
        ChangeOperation change = (ChangeOperation) push.getValue().getChanges().get(0);
        assertThat(change).isInstanceOf(ChangeOperation.CreateResourceOperation.class);
        return ChangeOperation.getResourceFromChange(change);
    }

    @Test
    @DisplayName("the first save of an override keeps the inherited copy's hint scope, not the platform's default")
    void overrideKeepsTheInheritedHintScope() throws IOException, PushException {
        Resource written = pushedOverride(PATH, "code.py", Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(PATH))
            .putData("code.py", "x = 0\n").putAttribute("hintScope", 1).build());

        assertThat(written.getAttribute("hintScope").map(Object::toString)).contains("1");
    }

    @Test
    @DisplayName("the first save of an override keeps the inherited copy's documentation and, as in the Designer, is not restricted")
    void overrideKeepsDocumentationAndIsNotRestricted() throws IOException, PushException {
        Resource written = pushedOverride(PATH, "code.py", Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(PATH))
            .putData("code.py", "x = 0\n").setRestricted(true).setDocumentation("the parent's notes").build());

        assertThat(written.isRestricted()).isFalse();
        assertThat(written.getDocumentation()).isEqualTo("the parent's notes");
    }

    @Test
    @DisplayName("the first save of an override does not carry the parent's modification stamp")
    void overrideDropsTheInheritedModificationStamp() throws IOException, PushException {
        Resource written = pushedOverride(PATH, "code.py", Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(PATH))
            .putData("code.py", "x = 0\n").putAttribute("hintScope", 1)
            .putAttribute("lastModification", "designer, 02/01/2026")
            .putAttribute("lastModificationSignature", "deadbeef").build());

        assertThat(written.getAttributes()).doesNotContainKeys(
            HandlerSupport.MODIFICATION_ATTRIBUTES.toArray(String[]::new));
        assertThat(written.getAttribute("hintScope").map(Object::toString)).contains("1");
    }

    @Test
    @DisplayName("the first save of an overridden Web Dev endpoint keeps its config.json and its other verbs")
    void webDevOverrideKeepsTheInheritedFiles() throws IOException, PushException {
        String endpoint = "com.inductiveautomation.webdev/resources/guarded";
        String config = "{\"resource-type\":\"python-resource\",\"doGet\":{\"enabled\":true,\"require-auth\":true,"
            + "\"required-roles\":\"Administrator\"},\"doPost\":{\"enabled\":true,\"require-auth\":true}}";
        Resource written = pushedOverride(endpoint, "doGet.py", Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(endpoint))
            .putData("config.json", config).putData("doGet.py", "def doGet(request, session):\n\tpass")
            .putData("doPost.py", "def doPost(request, session):\n\tpass").build());

        assertThat(written.getDataKeys()).containsExactlyInAnyOrder("config.json", "doGet.py", "doPost.py");
        assertThat(written.getData("config.json").map(b -> b.getBytesAsString())).contains(config);
        assertThat(written.getData("doPost.py").map(b -> b.getBytesAsString()))
            .contains("def doPost(request, session):\n\tpass");
        assertThat(written.getData("doGet.py").map(b -> b.getBytesAsString())).contains("x = 1\n");
    }

    @Test
    @DisplayName("the first save of an overridden Web Dev text resource changes only the text in its config.json")
    void webDevTextOverrideChangesOnlyTheText() throws IOException, PushException {
        String endpoint = "com.inductiveautomation.webdev/resources/page";
        String config = "{\"resource-type\":\"text-resource\",\"content-type\":\"text/css\","
            + "\"doGet\":{\"require-auth\":true,\"required-roles\":\"Administrator\"},\"text\":\"a {}\"}";
        Resource written = pushedOverride(endpoint, "config.json#text", Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(endpoint))
            .putData("config.json", config).build());

        assertThat(written.getDataKeys()).containsExactly("config.json");
        assertThat(JsonParser.parseString(written.getData("config.json").orElseThrow().getBytesAsString()))
            .isEqualTo(JsonParser.parseString(config.replace("a {}", "x = 1\\n")));
    }

    @Test
    @DisplayName("a text save of a Web Dev resource that nothing holds is refused, and writes nothing")
    void textSaveWithNothingToOverrideIsRefused() throws IOException, PushException {
        when(req.getParameter("path")).thenReturn("com.inductiveautomation.webdev/resources/page");
        when(req.readBody()).thenReturn("{\"source\":\"a {}\",\"key\":\"config.json#text\"}");

        Object body = write(null);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verify(projectManager, never()).push(any(PushOperation.class));
        assertThat(((JsonObject) body).get("error").getAsString()).contains("Invalid data key");
    }

    /**
     * Each gateway event type with the settings its resource.json really carries
     * (the allowlists in ScriptResourceTypes, each measured off a real resource):
     * a timer, a message handler, a scheduled script, a tag change script and the
     * Startup singleton, whose path has no name.
     */
    static Stream<Arguments> eventTypes() {
        return Stream.of(
            Arguments.of("ignition/timer/Tick", "handleTimerEvent.py",
                "{\"delay\": 12345, \"enabled\": false, \"fixedDelay\": true, \"sharedThread\": false}"),
            Arguments.of("ignition/message/Ping", "handleMessage.py",
                "{\"enabled\": false, \"threadType\": \"Shared\"}"),
            Arguments.of("ignition/scheduled/Nightly", "handleScheduleEvent.py",
                "{\"enabled\": false, \"cronExpression\": \"0 2 * * *\"}"),
            Arguments.of("ignition/tag-change/Watch", "onTagChange.py",
                "{\"enabled\": false, \"paths\": [\"[default]A201\", \"[default]B7\"],"
                    + " \"changeTypes\": [\"ValueChange\", \"QualityChange\"]}"),
            Arguments.of("ignition/startup", "onStartup.py", "{\"enabled\": false}"));
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("eventTypes")
    @DisplayName("the first save of an overridden event script keeps the inherited copy's settings")
    void eventOverrideKeepsTheInheritedSettings(String path, String key, String settingsJson)
            throws IOException, PushException {
        com.inductiveautomation.ignition.common.gson.JsonObject settings =
            com.inductiveautomation.ignition.common.gson.JsonParser.parseString(settingsJson).getAsJsonObject();
        ResourceBuilder parent = Resource.newBuilder()
            .setResourceCollectionName("Parent").setResourcePath(HandlerSupport.decodePath(path))
            .putData(key, "pass");
        settings.entrySet().forEach(e -> parent.putAttribute(e.getKey(), e.getValue()));

        Resource written = pushedOverride(path, key, parent.build());

        assertThat(written.getAttributes()).isEqualTo(settings.asMap());
        assertThat(written.getDataKeys()).containsExactly(key);
        assertThat(written.getData(key).map(b -> b.getBytesAsString())).contains("x = 1\n");
    }
}
