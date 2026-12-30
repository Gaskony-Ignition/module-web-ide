package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.inductiveautomation.ignition.common.ImmutableBytes;
import com.inductiveautomation.ignition.common.db.namedquery.NamedQuery;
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
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * The named-query routes' refusals, and the two operations that touch more than
 * one resource.
 *
 * <p>The precondition tests exist for the same reason the script ones do: the risk
 * is not that a legitimate save fails — the user sees that at once — but that one
 * succeeds against something they did not mean. A stale write, a parent project's
 * copy, or a folder rename that moved the folder and left its children behind are
 * all silent.</p>
 */
class NamedQueryRouteHandlerTest {

    private static final String PROJECT = "MyProject";
    private static final String PATH = "Orders/Insert";

    private ProjectManager projectManager;
    private NamedQueryRouteHandler handler;
    private RequestContext req;
    private HttpServletResponse resp;
    private RuntimeResourceCollection collection;
    private final List<Resource> merged = new ArrayList<>();

    @BeforeEach
    void setUp() {
        projectManager = Mockito.mock(ProjectManager.class);
        // No GatewayContext: the datasource list is the only thing that needs one,
        // and its absence must degrade to an empty dropdown rather than a failure.
        handler = new NamedQueryRouteHandler(projectManager, null);
        req = Mockito.mock(RequestContext.class, Mockito.RETURNS_DEEP_STUBS);
        resp = Mockito.mock(HttpServletResponse.class);
        collection = Mockito.mock(RuntimeResourceCollection.class);
        merged.clear();
        when(collection.getResources()).thenReturn(merged);
        when(projectManager.find(PROJECT)).thenReturn(Optional.of(collection));
        when(projectManager.isMutable(PROJECT)).thenReturn(true);
        when(projectManager.getResource(anyString(), any(ResourcePath.class)))
            .thenReturn(Optional.empty());
        when(collection.getResource(any(ResourcePath.class))).thenReturn(Optional.empty());
    }

    // ==================== fixtures ====================

    private static ResourcePath path(String name) {
        return new ResourcePath(NamedQuery.RESOURCE_TYPE, name);
    }

    private static ResourceSignature signature(String name, String token) {
        return new ResourceSignature(new ResourceId(PROJECT, path(name)),
            ImmutableBytes.ofString(token));
    }

    /** A real resource, built by the platform's own serialiser. */
    private static Resource realResource(String name, String sql, String token) {
        NamedQuery q = NamedQueryRouteHandler.newQuery();
        q.setQuery(sql);
        Resource built = Resource.newBuilder()
            .copyFrom(NamedQueryCodecTest.build(q))
            .setResourceCollectionName(PROJECT)
            .setResourcePath(path(name))
            .build();
        Resource spy = Mockito.spy(built);
        // The signature is derived from a real push in production; here it has to
        // be stated so the precondition assertions have something to compare.
        Mockito.doReturn(signature(name, token)).when(spy).getResourceSignature();
        Mockito.doReturn(PROJECT).when(spy).getDefiningCollectionName();
        Mockito.doReturn(List.of(PROJECT)).when(spy).getDefiningCollectionNames();
        return spy;
    }

    /** Present in this project AND in the merged view — the ordinary local case. */
    private void givenOwnResource(Resource resource) {
        ResourcePath rp = resource.getResourcePath();
        when(projectManager.getResource(PROJECT, rp)).thenReturn(Optional.of(resource));
        when(collection.getResource(rp)).thenReturn(Optional.of(resource));
        merged.add(resource);
    }

    private void givenRequest(String project, String pathParam, String ifMatch) {
        when(req.getParameter("project")).thenReturn(project);
        when(req.getParameter("path")).thenReturn(pathParam);
        HttpServletRequest raw = Mockito.mock(HttpServletRequest.class);
        when(raw.getHeader("If-Match")).thenReturn(ifMatch);
        when(req.getRequest()).thenReturn(raw);
    }

    private void givenBody(String json) throws IOException {
        when(req.readBody()).thenReturn(json);
    }

    private void givenPushSucceeds() throws PushException {
        when(projectManager.push(any(PushOperation.class)))
            .thenReturn(CompletableFuture.completedFuture(null));
    }

    @SuppressWarnings("unchecked")
    private List<ChangeOperation> capturePushedOps() throws PushException {
        ArgumentCaptor<PushOperation> captor = ArgumentCaptor.forClass(PushOperation.class);
        verify(projectManager).push(captor.capture());
        return (List<ChangeOperation>) (List<?>) captor.getValue().getChanges();
    }

    private void verifyNothingPushed() throws PushException {
        verify(projectManager, never()).push(any(PushOperation.class));
    }

    // ==================== content write: 428 / 409 ====================

    @Test
    @DisplayName("content: a modify with no If-Match is a 428")
    void contentModifyWithoutIfMatchIs428() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"SELECT 2\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HandlerSupport.SC_PRECONDITION_REQUIRED);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("content: a stale If-Match is a 409")
    void contentModifyWithStaleIfMatchIs409() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, signature(PATH, "stale").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("content: a matching If-Match reaches the push — the guard is not vacuous")
    void contentModifyWithMatchingIfMatchPushes() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");
        givenPushSucceeds();

        handler.writeContent(req, resp);

        assertThat(capturePushedOps()).hasSize(1);
    }

    @Test
    @DisplayName("content: a CREATE needs no If-Match, and lands at the pinned defaults")
    void contentCreateNeedsNoIfMatch() throws IOException, PushException {
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"SELECT 1\"}");
        givenPushSucceeds();

        handler.writeContent(req, resp);

        List<ChangeOperation> ops = capturePushedOps();
        assertThat(ops).hasSize(1);
        Resource created = ChangeOperation.getResourceFromChange(ops.get(0));
        assertThat(created.getVersion()).isEqualTo(NamedQuery.CURRENT_RESOURCE_VERSION);
        assertThat(created.getAttribute("type").orElseThrow().getAsString()).isEqualTo("Query");
        assertThat(created.getAttribute("enabled").orElseThrow().getAsBoolean()).isTrue();
        assertThat(created.getAttribute("maxReturnSize").orElseThrow().getAsLong())
            .isEqualTo(100L);
    }

    /** In the merged view only: the parent's copy, which this project does not own. */
    private void givenInheritedResource(Resource resource) {
        when(collection.getResource(resource.getResourcePath())).thenReturn(Optional.of(resource));
    }

    @Test
    @DisplayName("content: the signature of a query that is gone is a 404, never a create")
    void contentWithASignatureForAGoneQueryIs404() throws IOException, PushException {
        givenRequest(PROJECT, PATH, signature(PATH, "read").toString());
        givenBody("{\"sql\":\"SELECT 1\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_NOT_FOUND);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("content: an inherited query is overridden with the parent's signature")
    void contentOverridesAnInheritedQuery() throws IOException, PushException {
        givenInheritedResource(realResource(PATH, "SELECT 1", "parent"));
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");
        givenPushSucceeds();

        handler.writeContent(req, resp);

        assertThat(capturePushedOps()).hasSize(1);
    }

    @Test
    @DisplayName("content: an inherited query that changed since it was read is a 409")
    void contentOverAnInheritedQueryThatMovedIs409() throws IOException, PushException {
        givenInheritedResource(realResource(PATH, "SELECT 1", "parent, saved again"));
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("settings: an inherited query that changed since it was read is a 409")
    void settingsOverAnInheritedQueryThatMovedIs409() throws IOException, PushException {
        givenInheritedResource(realResource(PATH, "SELECT 1", "parent, saved again"));
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody("{\"settings\":{\"enabled\":false}}");

        handler.writeSettings(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }

    /** The parent's copy with the resource fields the query itself does not hold. */
    private void givenInheritedQuery(String name, boolean overridable, String documentation) {
        Resource parent = Mockito.spy(realResource(name, "SELECT 1", "parent").toBuilder()
            .setOverridable(overridable).setDocumentation(documentation).build());
        Mockito.doReturn(signature(name, "parent")).when(parent).getResourceSignature();
        Mockito.doReturn("Parent").when(parent).getDefiningCollectionName();
        givenInheritedResource(parent);
    }

    @ParameterizedTest(name = "{0}")
    @ValueSource(strings = {"content", "settings"})
    @DisplayName("an override of a query the parent does not let be overridden is refused")
    void overrideOfANonOverridableQueryIs409(String half) throws IOException, PushException {
        givenInheritedQuery(PATH, false, "");
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody("{\"sql\":\"SELECT 2\",\"settings\":{\"enabled\":false}}");

        Object body = "content".equals(half) ? handler.writeContent(req, resp) : handler.writeSettings(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
        assertThat(((JsonObject) body).get("error").getAsString()).contains(PATH, "overridden");
    }

    @Test
    @DisplayName("content: a create with no signature is refused when the name is inherited")
    void unsignedCreateOverAnInheritedQueryIs409() throws IOException, PushException {
        givenInheritedQuery(PATH, true, "");
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"\"}");

        Object body = handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
        assertThat(((JsonObject) body).get("error").getAsString()).contains("'" + PATH + "'", "inherited", "Refresh");
    }

    @ParameterizedTest(name = "{0}")
    @CsvSource(delimiter = '|', value = {
        "content|{\"sql\":\"SELECT 2\"}|the parent's notes",
        "settings|{\"settings\":{\"enabled\":false}}|the parent's notes",
        "settings|{\"settings\":{\"description\":\"\"}}|''"})
    @DisplayName("the first save of an override keeps the inherited documentation, unless it clears it")
    void overrideKeepsTheInheritedDocumentation(String half, String body, String expected)
            throws IOException, PushException {
        givenInheritedQuery(PATH, true, "the parent's notes");
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody(body);
        givenPushSucceeds();

        if ("content".equals(half)) {
            handler.writeContent(req, resp);
        } else {
            handler.writeSettings(req, resp);
        }

        assertThat(ChangeOperation.getResourceFromChange(capturePushedOps().get(0)).getDocumentation())
            .isEqualTo(expected);
    }

    @Test
    @DisplayName("overriding by the SQL and then clearing the description clears the child's copy")
    void overrideBySqlThenClearedDescription() throws IOException, PushException {
        givenInheritedQuery(PATH, true, "the parent's notes");
        givenRequest(PROJECT, PATH, signature(PATH, "parent").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");
        givenPushSucceeds();
        handler.writeContent(req, resp);
        Resource child = ChangeOperation.getResourceFromChange(capturePushedOps().get(0));
        Mockito.clearInvocations(projectManager);

        assertThat(child.getDocumentation()).isEqualTo("the parent's notes");
        assertThat(savedOver(child, "{\"settings\":{\"description\":\"\"}}").getDocumentation()).isEmpty();
    }

    @Test
    @DisplayName("settings: clearing the description of the project's own query clears it")
    void clearedDescriptionIsCleared() throws IOException, PushException {
        assertThat(savedOver(described(), "{\"settings\":{\"description\":\"\"}}").getDocumentation()).isEmpty();
    }

    @ParameterizedTest(name = "description attribute: {0}")
    @ValueSource(strings = {"", "an older text"})
    @DisplayName("content: an SQL-only save keeps the description the page shows")
    void sqlOnlySaveKeepsTheDescription(String attribute) throws IOException, PushException {
        ResourceBuilder held = described().toBuilder();
        if (!attribute.isEmpty()) {
            held.putAttribute("description", attribute);
        }

        assertThat(savedOver(held.build(), "{\"sql\":\"SELECT 2\"}").getDocumentation()).isEqualTo("own notes");
    }

    private static Resource described() {
        return realResource(PATH, "SELECT 1", "read").toBuilder().setDocumentation("own notes").build();
    }

    /** What a save of the project's own query pushes: its SQL if the body has any, otherwise its settings. */
    private Resource savedOver(Resource own, String body) throws IOException, PushException {
        Resource held = Mockito.spy(own);
        Mockito.doReturn(signature(PATH, "read")).when(held).getResourceSignature();
        givenOwnResource(held);
        givenRequest(PROJECT, PATH, signature(PATH, "read").toString());
        givenBody(body);
        givenPushSucceeds();
        if (body.contains("\"sql\"")) {
            handler.writeContent(req, resp);
        } else {
            handler.writeSettings(req, resp);
        }
        return ChangeOperation.getResourceFromChange(capturePushedOps().get(0));
    }

    @Test
    @DisplayName("rename: a destination the parent does not let be overridden is a 409, and nothing is deleted")
    void renameOntoANonOverridableQueryIs409() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenInheritedQuery("Orders/Locked", false, "");
        givenRequest(PROJECT, null, signature(PATH, "current").toString());
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Locked\"}");

        Object body = handler.rename(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
        assertThat(((JsonObject) body).get("error").getAsString()).contains("Orders/Locked", "overridden");
    }

    @ParameterizedTest(name = "override: {0}")
    @ValueSource(strings = {"", ",\"override\":[]", ",\"override\":[\"Orders/Other\"]"})
    @DisplayName("rename: onto an inherited query nobody confirmed is a 409 naming it, and nothing is pushed")
    void renameOntoAnInheritedQueryAsks(String override) throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenInheritedQuery("Orders/Taken", true, "");
        givenRequest(PROJECT, null, signature(PATH, "current").toString());
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Taken\"" + override + "}");

        JsonObject body = (JsonObject) handler.rename(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
        assertThat(body.getAsJsonArray("overrides").toString())
            .isEqualTo("[{\"path\":\"Orders/Taken\",\"owner\":\"Parent\"}]");
    }

    @Test
    @DisplayName("rename: onto an inherited query goes through once it is confirmed")
    void confirmedRenameOverridesAnInheritedQuery() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenInheritedQuery("Orders/Taken", true, "");
        givenRequest(PROJECT, null, signature(PATH, "current").toString());
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Taken\",\"override\":[\"Orders/Taken\"]}");
        givenPushSucceeds();

        handler.rename(req, resp);

        assertThat(capturePushedOps()).hasSize(2);
    }

    @ParameterizedTest(name = "{0}")
    @ValueSource(strings = {"content", "settings"})
    @DisplayName("a save of the project's own query, locked by the parent since, is refused whatever signature it carries")
    void saveOfAnOwnQueryTheParentLockedIs409(String half) throws IOException, PushException {
        Resource own = realResource(PATH, "SELECT 1", "current");
        when(projectManager.getResource(PROJECT, path(PATH))).thenReturn(Optional.of(own));
        givenInheritedQuery(PATH, false, "");
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());
        givenBody("{\"sql\":\"SELECT 2\",\"settings\":{\"enabled\":false}}");

        JsonObject body = (JsonObject) ("content".equals(half)
            ? handler.writeContent(req, resp) : handler.writeSettings(req, resp));

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
        assertThat(body.get("locked").getAsBoolean()).isTrue();
        assertThat(body.get("error").getAsString()).contains("overridden", "The gateway uses the parent's copy");
    }

    @Test
    @DisplayName("a project's own query that says it may not be overridden is still the project's to save")
    void saveOfAnOwnQueryThatChildrenMayNotOverride() throws IOException, PushException {
        Resource own = Mockito.spy(realResource(PATH, "SELECT 1", "current").toBuilder().setOverridable(false).build());
        Mockito.doReturn(signature(PATH, "current")).when(own).getResourceSignature();
        Mockito.doReturn(PROJECT).when(own).getDefiningCollectionName();
        givenOwnResource(own);
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());
        givenBody("{\"sql\":\"SELECT 2\"}");
        givenPushSucceeds();

        handler.writeContent(req, resp);

        assertThat(capturePushedOps()).hasSize(1);
    }

    @Test
    @DisplayName("content: settings ride along in the SAME push, so Ctrl+S cannot race itself")
    void contentWriteCarriesSettings() throws IOException, PushException {
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"SELECT :id\",\"settings\":{\"type\":\"ScalarQuery\","
            + "\"parameters\":[{\"identifier\":\"id\",\"sqlType\":\"Int4\"}]}}");
        givenPushSucceeds();

        handler.writeContent(req, resp);

        Resource created = ChangeOperation.getResourceFromChange(capturePushedOps().get(0));
        assertThat(created.getAttribute("type").orElseThrow().getAsString())
            .isEqualTo("ScalarQuery");
        // sqlType 2 is Int4 — a NAME on the wire, an INT on disk.
        assertThat(created.getAttribute("parameters").orElseThrow().toString())
            .contains("\"sqlType\":2");
    }

    @Test
    @DisplayName("content: a bad settings value refuses the whole write, SQL included")
    void badSettingsRefusesTheWholeWrite() throws IOException, PushException {
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"SELECT 1\",\"settings\":{\"cacheUnit\":\"FORTNIGHT\"}}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verifyNothingPushed();
    }

    // ==================== settings write: 428 / 409 ====================

    @Test
    @DisplayName("settings: no If-Match is a 428")
    void settingsWithoutIfMatchIs428() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"settings\":{\"enabled\":false}}");

        handler.writeSettings(req, resp);

        verify(resp).setStatus(HandlerSupport.SC_PRECONDITION_REQUIRED);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("settings: a stale If-Match is a 409")
    void settingsWithStaleIfMatchIs409() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, signature(PATH, "stale").toString());
        givenBody("{\"settings\":{\"enabled\":false}}");

        handler.writeSettings(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("settings: a matching If-Match pushes, and the SQL is not blanked")
    void settingsWriteKeepsTheSql() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1\n", "current"));
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());
        givenBody("{\"settings\":{\"enabled\":false}}");
        givenPushSucceeds();

        handler.writeSettings(req, resp);

        Resource written = ChangeOperation.getResourceFromChange(capturePushedOps().get(0));
        assertThat(written.getData(NamedQueryRouteHandler.QUERY_FILE).orElseThrow().getBytes())
            .isEqualTo("SELECT 1\n".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        assertThat(written.getAttribute("enabled").orElseThrow().getAsBoolean()).isFalse();
    }

    @Test
    @DisplayName("settings: an unknown key is a 400 and nothing is pushed")
    void settingsUnknownKeyIs400() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());
        givenBody("{\"settings\":{\"turbo\":true}}");

        handler.writeSettings(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("settings: a query this project does not define is a 404, never a create")
    void settingsOnAMissingQueryIs404() throws IOException, PushException {
        givenRequest(PROJECT, PATH, "anything");
        givenBody("{\"settings\":{\"enabled\":false}}");

        handler.writeSettings(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_NOT_FOUND);
        verifyNothingPushed();
    }

    // ==================== rename ====================

    @Test
    @DisplayName("rename: a QUERY requires If-Match, and answers {ok, signature}")
    void renameOfAQueryRequiresIfMatch() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, null, null);
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Add\"}");

        handler.rename(req, resp);

        verify(resp).setStatus(HandlerSupport.SC_PRECONDITION_REQUIRED);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("rename: a query moves as one create and one delete, in ONE push")
    void renameOfAQueryIsCreateAndDelete() throws IOException, PushException {
        Resource source = realResource(PATH, "SELECT 1\n", "current");
        givenOwnResource(source);
        givenRequest(PROJECT, null, signature(PATH, "current").toString());
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Add\"}");
        givenPushSucceeds();

        Object body = handler.rename(req, resp);

        List<ChangeOperation> ops = capturePushedOps();
        assertThat(ops).hasSize(2);
        assertThat(ChangeOperation.getResourceFromChange(ops.get(0)).getResourcePath())
            .isEqualTo(path("Orders/Add"));
        // The SQL must arrive byte-identical: a rename that reformats turns into a
        // full-file diff on every move.
        assertThat(ChangeOperation.getResourceFromChange(ops.get(0))
            .getData(NamedQueryRouteHandler.QUERY_FILE).orElseThrow().getBytes())
            .isEqualTo("SELECT 1\n".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        assertThat(((JsonObject) body).get("ok").getAsBoolean()).isTrue();
        assertThat(((JsonObject) body).has("moved")).isFalse();
    }

    @Test
    @DisplayName("rename: an IMPLIED folder needs no If-Match and takes its children with it")
    void renameOfAnImpliedFolderMovesChildren() throws IOException, PushException {
        // No resource at "Orders" — the folder exists only because query paths
        // contain slashes. Demanding an If-Match for it would make renaming a
        // folder impossible rather than safe.
        givenOwnResource(realResource("Orders/Insert", "SELECT 1", "a"));
        givenOwnResource(realResource("Orders/Update", "SELECT 2", "b"));
        givenRequest(PROJECT, null, null);
        givenBody("{\"path\":\"Orders\",\"newPath\":\"Sales\"}");
        givenPushSucceeds();

        Object body = handler.rename(req, resp);

        List<ChangeOperation> ops = capturePushedOps();
        assertThat(ops).hasSize(4);
        assertThat(List.of(
            ChangeOperation.getResourceFromChange(ops.get(0)).getResourcePath(),
            ChangeOperation.getResourceFromChange(ops.get(2)).getResourcePath()))
            .containsExactlyInAnyOrder(path("Sales/Insert"), path("Sales/Update"));

        JsonArray moved = ((JsonObject) body).getAsJsonArray("moved");
        assertThat(moved).hasSize(2);
        assertThat(moved.get(0).getAsJsonObject().get("from").getAsString())
            .startsWith("Orders/");
        assertThat(moved.get(0).getAsJsonObject().get("to").getAsString())
            .startsWith("Sales/");
    }

    @Test
    @DisplayName("rename: a destination that already exists is a 409, before anything is pushed")
    void renameOntoAnExistingPathIs409() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenOwnResource(realResource("Orders/Add", "SELECT 2", "other"));
        givenRequest(PROJECT, null, signature(PATH, "current").toString());
        givenBody("{\"path\":\"" + PATH + "\",\"newPath\":\"Orders/Add\"}");

        handler.rename(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("rename: moving a folder into itself is refused")
    void renameIntoItselfIsRefused() throws IOException, PushException {
        givenOwnResource(realResource("Orders/Insert", "SELECT 1", "a"));
        givenRequest(PROJECT, null, null);
        givenBody("{\"path\":\"Orders\",\"newPath\":\"Orders/Nested\"}");

        handler.rename(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("rename: nothing at the path at all is a 404")
    void renameOfNothingIs404() throws IOException, PushException {
        givenRequest(PROJECT, null, "sig");
        givenBody("{\"path\":\"Nowhere\",\"newPath\":\"Elsewhere\"}");

        handler.rename(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_NOT_FOUND);
        verifyNothingPushed();
    }

    // ==================== delete ====================

    @Test
    @DisplayName("delete: no If-Match is a 428")
    void deleteWithoutIfMatchIs428() throws IOException, PushException {
        givenOwnResource(realResource(PATH, "SELECT 1", "current"));
        givenRequest(PROJECT, PATH, null);

        handler.delete(req, resp);

        verify(resp).setStatus(HandlerSupport.SC_PRECONDITION_REQUIRED);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("delete: an inherited-only query is a 404, never a delete of the parent's copy")
    void deleteOfAnInheritedQueryIs404() throws IOException, PushException {
        // The merged lookup would find the parent's copy. Deleting that would edit
        // a project the caller never named.
        Resource inherited = realResource(PATH, "SELECT 1", "current");
        when(collection.getResource(path(PATH))).thenReturn(Optional.of(inherited));
        givenRequest(PROJECT, PATH, signature(PATH, "current").toString());

        handler.delete(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_NOT_FOUND);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("delete: a folder takes its children with it, in one push")
    void deleteOfAFolderTakesChildren() throws IOException, PushException {
        givenOwnResource(realResource("Orders", "", "folder"));
        givenOwnResource(realResource("Orders/Insert", "SELECT 1", "a"));
        givenRequest(PROJECT, "Orders", signature("Orders", "folder").toString());
        givenPushSucceeds();

        handler.delete(req, resp);

        assertThat(capturePushedOps()).hasSize(2);
    }

    // ==================== reads: the legacy flag ====================

    @Test
    @DisplayName("a version-1 query LISTS with legacy:true and the platform's defaults, unmodified")
    void legacyQueryIsFlaggedNotRepaired() throws PushException {
        // The gateway cannot read a version-1 resource either — see
        // docs/NAMED-QUERIES.md §1.5 — so the listing says so instead of showing
        // attributes nothing acts on. And it does NOT rewrite it: a listing is a
        // read.
        Resource legacy = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName(PROJECT)
            .setResourcePath(path(PATH))
            .setVersion(1)
            .putData(NamedQueryRouteHandler.QUERY_FILE, "SELECT 1")
            .putAttribute("type", "UpdateQuery")
            .build());
        Mockito.doReturn(signature(PATH, "legacy")).when(legacy).getResourceSignature();
        Mockito.doReturn(PROJECT).when(legacy).getDefiningCollectionName();
        Mockito.doReturn(List.of(PROJECT)).when(legacy).getDefiningCollectionNames();
        givenOwnResource(legacy);
        when(req.getParameter("project")).thenReturn(PROJECT);

        JsonObject body = (JsonObject) handler.list(req, resp);

        JsonObject row = body.getAsJsonArray("queries").get(0).getAsJsonObject();
        assertThat(row.get("legacy").getAsBoolean()).isTrue();
        assertThat(row.get("path").getAsString()).isEqualTo(PATH);
        // The platform's default, NOT the "UpdateQuery" attribute — because the
        // attribute is not what the gateway reads on a version-1 resource.
        assertThat(row.get("type").getAsString()).isEqualTo("Query");
        verifyNothingPushed();
    }

    @Test
    @DisplayName("a current query lists with legacy:false and its real settings")
    void currentQueryListsItsSettings() {
        Resource current = realResource(PATH, "SELECT 1", "sig");
        givenOwnResource(current);
        when(req.getParameter("project")).thenReturn(PROJECT);

        JsonObject row = ((JsonObject) handler.list(req, resp))
            .getAsJsonArray("queries").get(0).getAsJsonObject();

        assertThat(row.get("legacy").getAsBoolean()).isFalse();
        assertThat(row.get("isFolder").getAsBoolean()).isFalse();
        assertThat(row.get("name").getAsString()).isEqualTo("Insert");
        assertThat(row.get("folder").getAsString()).isEqualTo("Orders");
        assertThat(row.get("origin").getAsString())
            .isEqualTo(ScriptResourceRouteHandler.ORIGIN_LOCAL);
    }

    @Test
    @DisplayName("the type's own folder is not listed as a query")
    void typeFolderIsNotListed() {
        // The platform reports `ignition/named-query` as a resource in its own
        // right once a project holds any query. Listed, it renders as a row named
        // after the type; addressable, it is writable.
        Resource typeFolder = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName(PROJECT)
            .setResourcePath(new ResourcePath(NamedQuery.RESOURCE_TYPE, ""))
            .setFolder(true)
            .build());
        Mockito.doReturn(signature("", "folder")).when(typeFolder).getResourceSignature();
        merged.add(typeFolder);
        when(req.getParameter("project")).thenReturn(PROJECT);

        assertThat(((JsonObject) handler.list(req, resp)).getAsJsonArray("queries")).isEmpty();
    }

    @Test
    @DisplayName("the settings read publishes the editable allowlist and the vocabulary")
    void settingsReadPublishesTheAllowlist() {
        givenOwnResource(realResource(PATH, "SELECT 1", "sig"));
        givenRequest(PROJECT, PATH, null);

        JsonObject body = (JsonObject) handler.readSettings(req, resp);

        assertThat(body.getAsJsonArray("editable"))
            .as("a non-empty editable list is the allowlist a write enforces")
            .isNotEmpty();
        assertThat(body.getAsJsonArray("editable").size())
            .isEqualTo(NamedQueryCodec.EDITABLE_KEYS.size());
        assertThat(body.getAsJsonObject("vocabulary").getAsJsonArray("sqlType")).hasSize(10);
        assertThat(body.getAsJsonArray("databases"))
            .as("no GatewayContext means an empty dropdown, not a failed read")
            .isEmpty();
        assertThat(body.get("legacy").getAsBoolean()).isFalse();
    }

    @Test
    @DisplayName("an UNCHANGED settings POST on a legacy query still pushes, and lands at version 2")
    void settingsSaveRepairsALegacyQuery() throws IOException, PushException {
        // The client posts the settings it just read, unedited, to repair a
        // version-1 query. If this path short-circuited on "nothing changed", the
        // repair would silently do nothing and the query would stay unrunnable —
        // with a success response on screen.
        Resource legacy = Mockito.spy(Resource.newBuilder()
            .setResourceCollectionName(PROJECT)
            .setResourcePath(path(PATH))
            .setVersion(1)
            .putData(NamedQueryRouteHandler.QUERY_FILE, "SELECT 1\n")
            .build());
        Mockito.doReturn(signature(PATH, "legacy")).when(legacy).getResourceSignature();
        Mockito.doReturn(PROJECT).when(legacy).getDefiningCollectionName();
        Mockito.doReturn(List.of(PROJECT)).when(legacy).getDefiningCollectionNames();
        givenOwnResource(legacy);
        givenRequest(PROJECT, PATH, signature(PATH, "legacy").toString());
        givenBody("{\"settings\":{\"type\":\"Query\",\"enabled\":true}}");
        givenPushSucceeds();

        handler.writeSettings(req, resp);

        Resource written = ChangeOperation.getResourceFromChange(capturePushedOps().get(0));
        assertThat(written.getVersion()).isEqualTo(NamedQuery.CURRENT_RESOURCE_VERSION);
        // And the SQL the resource already held is carried across, not blanked:
        // fromResource returns a null query for a legacy resource, so without the
        // data-key fallback the repair would erase the user's SQL.
        assertThat(written.getData(NamedQueryRouteHandler.QUERY_FILE).orElseThrow().getBytes())
            .isEqualTo("SELECT 1\n".getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }

    // ==================== path validation ====================

    @Test
    @DisplayName("a traversal segment in the path is refused before any lookup")
    void traversalIsRefused() throws IOException, PushException {
        givenRequest(PROJECT, "Orders/../../etc", null);
        givenBody("{\"sql\":\"SELECT 1\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("an empty segment is refused — 'Orders//Insert' is not a path")
    void emptySegmentIsRefused() throws IOException, PushException {
        givenRequest(PROJECT, "Orders//Insert", null);
        givenBody("{\"sql\":\"SELECT 1\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_BAD_REQUEST);
        verifyNothingPushed();
    }

    @Test
    @DisplayName("an immutable project refuses every write with a 409")
    void immutableProjectIs409() throws IOException, PushException {
        when(projectManager.isMutable(PROJECT)).thenReturn(false);
        givenRequest(PROJECT, PATH, null);
        givenBody("{\"sql\":\"SELECT 1\"}");

        handler.writeContent(req, resp);

        verify(resp).setStatus(HttpServletResponse.SC_CONFLICT);
        verifyNothingPushed();
    }
}
