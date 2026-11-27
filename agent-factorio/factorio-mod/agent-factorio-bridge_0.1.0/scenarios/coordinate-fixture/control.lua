local function prepare_player(player)
  local surface = game.surfaces["nauvis"]
  player.teleport({12.5, -8.25}, surface)
  for _, entity in ipairs(surface.find_entities({{10, -11}, {17, -4}})) do
    if entity.valid and entity.type ~= "character" then
      entity.destroy()
    end
  end
  surface.create_entity({
    name = "stone-furnace",
    position = {14.5, -8.25},
    force = player.force
  })
  surface.create_entity({
    name = "iron-ore",
    position = {12.5, -5.25},
    amount = 1000
  })
  local left = surface.create_entity({
    name = "constant-combinator",
    position = {10.5, -8.5},
    force = player.force
  })
  local right = surface.create_entity({
    name = "constant-combinator",
    position = {10.5, -6.5},
    force = player.force
  })
  local left_connector = left.get_wire_connector(
    defines.wire_connector_id.circuit_red,
    true
  )
  local right_connector = right.get_wire_connector(
    defines.wire_connector_id.circuit_red,
    true
  )
  left_connector.connect_to(right_connector)
  player.insert({name = "iron-plate", count = 42})
  if remote.interfaces["agent_factorio_bridge"] ~= nil then
    remote.call("agent_factorio_bridge", "export_context", player.index)
  end
  storage.coordinate_fixture_prepared = true
end

script.on_event(defines.events.on_player_created, function(event)
  prepare_player(game.get_player(event.player_index))
end)

script.on_nth_tick(30, function()
  if not storage.coordinate_fixture_prepared then
    local player = game.get_player(1)
    if player ~= nil then
      prepare_player(player)
    end
  end
end)
