local PROTOCOL_VERSION = "1"
local PLAYER_STATE_PATH = "agent-factorio/player-spacetime.json"
local ENVIRONMENT_STATE_PATH = "agent-factorio/player-environment.json"
local GAME_DATA_PATH = "agent-factorio/game-data.json"
local ENVIRONMENT_RADIUS = 32
local ENTITY_LIMIT = 256
local RESOURCE_LIMIT = 256
local CIRCUIT_NETWORK_LIMIT = 256
local CIRCUIT_CONNECTION_LIMIT = 512
local CIRCUIT_SIGNAL_LIMIT = 128
local MOVEMENT_REFRESH_DISTANCE = 4

local function resolve_player(identifier)
  if identifier == nil or identifier == "" then
    return game.get_player(1)
  end
  local numeric_identifier = tonumber(identifier)
  if numeric_identifier ~= nil then
    return game.get_player(numeric_identifier)
  end
  return game.get_player(identifier)
end

local function player_error(observed_at_tick)
  return {
    protocol_version = PROTOCOL_VERSION,
    ok = false,
    observed_at_tick = observed_at_tick,
    error = {
      code = "PLAYER_NOT_FOUND",
      message = "The requested player does not exist."
    }
  }
end

local function player_identity(player)
  return {
    index = player.index,
    name = player.name,
    connected = player.connected,
    character_present = player.character ~= nil
  }
end

local function time_coordinate(observed_at_tick)
  return {tick = observed_at_tick, ticks_per_second = 60}
end

local function space_coordinate(player)
  local position = player.physical_position
  local surface = player.physical_surface
  return {
    coordinate_system = "factorio-map-position",
    surface_name = surface.name,
    surface_index = surface.index,
    position = {x = position.x, y = position.y}
  }
end

local function observe_player(identifier)
  local observed_at_tick = game.tick
  local player = resolve_player(identifier)
  if player == nil then
    return player_error(observed_at_tick)
  end
  return {
    protocol_version = PROTOCOL_VERSION,
    ok = true,
    observed_at_tick = observed_at_tick,
    data = {
      kind = "player-spacetime",
      observed_at_tick = observed_at_tick,
      player = player_identity(player),
      time = time_coordinate(observed_at_tick),
      space = space_coordinate(player)
    }
  }
end

local function inventory_snapshot(player)
  local inventory = player.get_main_inventory()
  if inventory == nil then
    return {
      available = false,
      items = {},
      total_count = 0,
      slot_count = 0,
      empty_slot_count = 0
    }
  end

  local items = {}
  local total_count = 0
  for _, item in ipairs(inventory.get_contents()) do
    items[#items + 1] = {
      name = item.name,
      quality = item.quality or "normal",
      count = item.count
    }
    total_count = total_count + item.count
  end
  table.sort(items, function(left, right)
    if left.name == right.name then
      return left.quality < right.quality
    end
    return left.name < right.name
  end)
  return {
    available = true,
    items = items,
    total_count = total_count,
    slot_count = #inventory,
    empty_slot_count = inventory.count_empty_stacks()
  }
end

local function distance_from(position, center)
  local x = position.x - center.x
  local y = position.y - center.y
  return math.sqrt(x * x + y * y)
end

local function entity_snapshot(entity, center)
  local snapshot = {
    name = entity.name,
    type = entity.type,
    position = {x = entity.position.x, y = entity.position.y},
    distance = distance_from(entity.position, center),
    direction = entity.direction,
    force = entity.force and entity.force.name or nil,
    status_code = entity.status,
    unit_number = entity.unit_number
  }
  if entity.health ~= nil then
    snapshot.health = entity.health
    snapshot.max_health = entity.max_health
  end
  local recipe_ok, recipe = pcall(function()
    return entity.get_recipe()
  end)
  if recipe_ok and recipe ~= nil then
    snapshot.recipe = recipe.name
  end
  return snapshot
end

local function sort_observations(left, right)
  if left.distance ~= right.distance then
    return left.distance < right.distance
  end
  if left.name ~= right.name then
    return left.name < right.name
  end
  return (left.unit_number or 0) < (right.unit_number or 0)
end

local function nearby_entities(player, center)
  local found = player.physical_surface.find_entities_filtered({
    position = center,
    radius = ENVIRONMENT_RADIUS,
    force = player.force
  })
  local entities = {}
  for _, entity in ipairs(found) do
    if entity.valid and entity.type ~= "character" and entity.type ~= "resource" then
      entities[#entities + 1] = entity_snapshot(entity, center)
    end
  end
  table.sort(entities, sort_observations)
  local truncated = #entities > ENTITY_LIMIT
  while #entities > ENTITY_LIMIT do
    entities[#entities] = nil
  end
  return entities, truncated
end

local function nearby_resources(player, center)
  local found = player.physical_surface.find_entities_filtered({
    position = center,
    radius = ENVIRONMENT_RADIUS,
    type = "resource"
  })
  local resources = {}
  for _, resource in ipairs(found) do
    if resource.valid then
      resources[#resources + 1] = {
        name = resource.name,
        position = {x = resource.position.x, y = resource.position.y},
        distance = distance_from(resource.position, center),
        amount = resource.amount or 0
      }
    end
  end
  table.sort(resources, sort_observations)
  local truncated = #resources > RESOURCE_LIMIT
  while #resources > RESOURCE_LIMIT do
    resources[#resources] = nil
  end
  return resources, truncated
end

local function circuit_color(wire_type)
  if wire_type == defines.wire_type.red then
    return "red"
  end
  if wire_type == defines.wire_type.green then
    return "green"
  end
  return nil
end

local function circuit_endpoint(connector, center, surface)
  local owner = connector.owner
  if owner == nil or not owner.valid then
    return nil
  end
  local same_surface = owner.surface.index == surface.index
  return {
    unit_number = owner.unit_number,
    entity_name = owner.name,
    entity_type = owner.type,
    surface_name = owner.surface.name,
    position = {x = owner.position.x, y = owner.position.y},
    connector_id = connector.wire_connector_id,
    in_scope = same_surface and
      distance_from(owner.position, center) <= ENVIRONMENT_RADIUS
  }
end

local function endpoint_key(endpoint)
  return table.concat({
    endpoint.surface_name,
    tostring(endpoint.unit_number or 0),
    endpoint.entity_name,
    string.format("%.6f", endpoint.position.x),
    string.format("%.6f", endpoint.position.y),
    tostring(endpoint.connector_id)
  }, ":")
end

local function signal_snapshot(value)
  local signal = value.signal
  if signal == nil or signal.name == nil or signal.type == nil then
    return nil
  end
  return {
    type = signal.type,
    name = signal.name,
    quality = signal.quality,
    count = value.count
  }
end

local function circuit_network_snapshot(network, color)
  local signals = {}
  for _, value in pairs(network.signals or {}) do
    local snapshot = signal_snapshot(value)
    if snapshot ~= nil then
      signals[#signals + 1] = snapshot
    end
  end
  table.sort(signals, function(left, right)
    if left.type ~= right.type then
      return left.type < right.type
    end
    if left.name ~= right.name then
      return left.name < right.name
    end
    return (left.quality or "") < (right.quality or "")
  end)
  local truncated = #signals > CIRCUIT_SIGNAL_LIMIT
  while #signals > CIRCUIT_SIGNAL_LIMIT do
    signals[#signals] = nil
  end
  return {
    network_id = network.network_id,
    color = color,
    connected_circuit_count = network.connected_circuit_count,
    signals = signals,
    signals_truncated = truncated
  }
end

local function nearby_circuit_networks(player, center)
  local surface = player.physical_surface
  local found = surface.find_entities_filtered({
    position = center,
    radius = ENVIRONMENT_RADIUS,
    force = player.force
  })
  local networks = {}
  local network_keys = {}
  local networks_truncated = false
  local connections = {}
  local connection_keys = {}
  local connections_truncated = false

  for _, entity in ipairs(found) do
    if entity.valid and entity.type ~= "character" and entity.type ~= "resource" then
      local connectors_ok, connectors = pcall(function()
        return entity.get_wire_connectors(false)
      end)
      if connectors_ok and connectors ~= nil then
        for connector_id, connector in pairs(connectors) do
          if connector.valid then
            local color = circuit_color(connector.wire_type)
            local network_id = connector.network_id
            if color ~= nil and network_id ~= nil and network_id > 0 then
              local network_key = color .. ":" .. tostring(network_id)
              if not network_keys[network_key] then
                network_keys[network_key] = true
                if #networks < CIRCUIT_NETWORK_LIMIT then
                  local network_ok, network = pcall(function()
                    return entity.get_circuit_network(connector_id)
                  end)
                  if network_ok and network ~= nil and network.valid then
                    networks[#networks + 1] =
                      circuit_network_snapshot(network, color)
                  end
                else
                  networks_truncated = true
                end
              end

              local source = circuit_endpoint(connector, center, surface)
              if source ~= nil then
                for _, connection in pairs(connector.real_connections) do
                  local target_connector = connection.target
                  if target_connector ~= nil and target_connector.valid then
                    local target = circuit_endpoint(target_connector, center, surface)
                    if target ~= nil then
                      local source_key = endpoint_key(source)
                      local target_key = endpoint_key(target)
                      local first = source
                      local second = target
                      if target_key < source_key then
                        first = target
                        second = source
                        source_key, target_key = target_key, source_key
                      end
                      local connection_key = color .. ":" .. source_key .. ":" .. target_key
                      if not connection_keys[connection_key] then
                        connection_keys[connection_key] = true
                        if #connections < CIRCUIT_CONNECTION_LIMIT then
                          connections[#connections + 1] = {
                            color = color,
                            network_id = network_id,
                            source = first,
                            target = second,
                            origin_code = connection.origin
                          }
                        else
                          connections_truncated = true
                        end
                      end
                    end
                  end
                end
              end
            end
          end
        end
      end
    end
  end

  table.sort(networks, function(left, right)
    if left.color ~= right.color then
      return left.color < right.color
    end
    return left.network_id < right.network_id
  end)
  table.sort(connections, function(left, right)
    if left.color ~= right.color then
      return left.color < right.color
    end
    if left.network_id ~= right.network_id then
      return left.network_id < right.network_id
    end
    local left_source = endpoint_key(left.source)
    local right_source = endpoint_key(right.source)
    if left_source ~= right_source then
      return left_source < right_source
    end
    return endpoint_key(left.target) < endpoint_key(right.target)
  end)
  return {
    networks = networks,
    connections = connections,
    network_limit = CIRCUIT_NETWORK_LIMIT,
    connection_limit = CIRCUIT_CONNECTION_LIMIT,
    signal_limit = CIRCUIT_SIGNAL_LIMIT,
    networks_truncated = networks_truncated,
    connections_truncated = connections_truncated
  }
end

local function observe_environment(identifier, revision)
  local observed_at_tick = game.tick
  local player = resolve_player(identifier)
  if player == nil then
    return player_error(observed_at_tick)
  end

  local position = player.physical_position
  local surface = player.physical_surface
  local entities, entities_truncated = nearby_entities(player, position)
  local resources, resources_truncated = nearby_resources(player, position)
  local circuit = nearby_circuit_networks(player, position)
  return {
    protocol_version = PROTOCOL_VERSION,
    ok = true,
    observed_at_tick = observed_at_tick,
    data = {
      kind = "player-environment",
      observed_at_tick = observed_at_tick,
      revision = revision,
      player = player_identity(player),
      time = time_coordinate(observed_at_tick),
      space = space_coordinate(player),
      inventory = inventory_snapshot(player),
      scope = {
        surface_name = surface.name,
        center = {x = position.x, y = position.y},
        radius = ENVIRONMENT_RADIUS,
        entity_limit = ENTITY_LIMIT,
        resource_limit = RESOURCE_LIMIT,
        entity_fields = {
          "direction", "force", "health", "max_health", "recipe", "status_code"
        }
      },
      entities = entities,
      resources = resources,
      circuit = circuit,
      completeness = {
        entities_truncated = entities_truncated,
        resources_truncated = resources_truncated
      }
    }
  }
end

local function collect_game_data()
  -- Read-only export of crafting machines and recipes. recipe.energy is the
  -- prototype crafting time; verify the unit convention against the live game
  -- during integration (iron-plate should be 3.2s).
  -- Factorio 2.x exposes prototypes through the global LuaPrototypes object.
  local machines = {}
  for name, entity in pairs(prototypes.get_entity_filtered({ { filter = "type", type = { "assembling-machine", "furnace", "rocket-silo" } } })) do
    local crafting_speed = entity.get_crafting_speed()
    if crafting_speed ~= nil and entity.energy_usage ~= nil then
      local spec = {
        categories = entity.crafting_categories,
        crafting_speed = crafting_speed,
        -- energy_usage is joules per tick; ×60 ticks/s ÷ 1000 = kW
        energy_kw = (entity.energy_usage or 0) * 60 / 1000,
        module_slots = entity.module_inventory_size or 0
      }
      local box = entity.selection_box
      if box ~= nil then
        spec.width = math.ceil(box.right_bottom.x - box.left_top.x)
        spec.height = math.ceil(box.right_bottom.y - box.left_top.y)
      end
      machines[name] = spec
    end
  end

  -- Non-crafting buildings relevant to layout (labs, biolabs) as footprint truth.
  local buildings = {}
  for name, entity in pairs(prototypes.get_entity_filtered({ { filter = "type", type = "lab" } })) do
    local box = entity.selection_box
    if box ~= nil then
      buildings[name] = {
        width = math.ceil(box.right_bottom.x - box.left_top.x),
        height = math.ceil(box.right_bottom.y - box.left_top.y),
        module_slots = entity.module_inventory_size or 0
      }
    end
  end

  -- Belt tiers use runtime prototype speed and underground reach.
  local belt_tiers = {}
  for name, entity in pairs(prototypes.get_entity_filtered({ { filter = "type", type = "underground-belt" } })) do
    if entity.type == "underground-belt" and entity.belt_speed ~= nil and entity.max_underground_distance ~= nil then
      belt_tiers[name] = {
        -- belt_speed is tiles per tick; ×60 ticks/s = tiles per second
        speed = entity.belt_speed * 60,
        underground_max_distance = entity.max_underground_distance
      }
    end
  end

  local recipes = {}
  for name, recipe in pairs(prototypes.recipe) do
    local ingredients = {}
    for _, ingredient in ipairs(recipe.ingredients) do
      ingredients[ingredient.name] = ingredient.amount
    end
    local products = {}
    for _, product in ipairs(recipe.products) do
      products[product.name] = (product.amount or 0) * (product.probability or 1)
    end
    recipes[name] = {
      category = recipe.categories[1] or "crafting",
      time_seconds = recipe.energy,
      ingredients = ingredients,
      products = products,
      hidden = recipe.hidden or false
    }
  end

  return {
    protocol_version = PROTOCOL_VERSION,
    exported_at_tick = game.tick,
    base_version = script.active_mods["base"],
    machines = machines,
    recipes = recipes,
    buildings = buildings,
    belt_tiers = belt_tiers
  }
end

local function write_game_data()
  helpers.write_file(GAME_DATA_PATH, helpers.table_to_json(collect_game_data()), false)
end

script.on_init(function()
  write_game_data()
end)

-- also refresh when loading an existing save whose mod set just changed
script.on_configuration_changed(function()
  write_game_data()
end)

local function ensure_storage()
  storage.agent_factorio_last_environment_positions =
    storage.agent_factorio_last_environment_positions or {}
  storage.agent_factorio_pending_environment_refresh =
    storage.agent_factorio_pending_environment_refresh or {}
  storage.agent_factorio_environment_revision =
    storage.agent_factorio_environment_revision or 0
end

local function remember_environment_position(player)
  ensure_storage()
  local position = player.physical_position
  storage.agent_factorio_last_environment_positions[player.index] = {
    surface_index = player.physical_surface.index,
    x = position.x,
    y = position.y
  }
end

local function write_player_spacetime(player_index)
  local player = game.get_player(player_index)
  if player == nil then
    return false
  end
  helpers.write_file(
    PLAYER_STATE_PATH,
    helpers.table_to_json(observe_player(player.index)),
    false
  )
  return true
end

local function write_player_environment(player_index)
  local player = game.get_player(player_index)
  if player == nil then
    return false
  end
  ensure_storage()
  storage.agent_factorio_environment_revision =
    storage.agent_factorio_environment_revision + 1
  helpers.write_file(
    ENVIRONMENT_STATE_PATH,
    helpers.table_to_json(observe_environment(
      player.index,
      storage.agent_factorio_environment_revision
    )),
    false
  )
  remember_environment_position(player)
  return true
end

local function write_all_player_state(player_index)
  local written = write_player_spacetime(player_index)
  if written then
    write_player_environment(player_index)
  end
  return written
end

local function environment_refresh_needed(player)
  ensure_storage()
  local previous = storage.agent_factorio_last_environment_positions[player.index]
  if previous == nil or previous.surface_index ~= player.physical_surface.index then
    return true
  end
  local position = player.physical_position
  local x = position.x - previous.x
  local y = position.y - previous.y
  return x * x + y * y >= MOVEMENT_REFRESH_DISTANCE * MOVEMENT_REFRESH_DISTANCE
end

local function write_player_position_event(event)
  if event.player_index == nil then
    return
  end
  write_player_spacetime(event.player_index)
  local player = game.get_player(event.player_index)
  if player ~= nil and environment_refresh_needed(player) then
    write_player_environment(event.player_index)
  end
end

local function write_player_environment_event(event)
  if event.player_index ~= nil then
    write_all_player_state(event.player_index)
  end
end

local function schedule_environment_refresh(player_index)
  ensure_storage()
  storage.agent_factorio_pending_environment_refresh[player_index] = game.tick + 1
end

local function schedule_player_input_refresh(event)
  if event.player_index ~= nil then
    schedule_environment_refresh(event.player_index)
  end
end

local function schedule_nearby_world_event(event)
  local player = game.get_player(1)
  if player == nil then
    return
  end
  local entity = event.entity or event.created_entity
  if entity == nil or not entity.valid then
    schedule_environment_refresh(player.index)
    return
  end
  if entity.surface.index ~= player.physical_surface.index then
    return
  end
  if distance_from(entity.position, player.physical_position) <= ENVIRONMENT_RADIUS then
    schedule_environment_refresh(player.index)
  end
end

script.on_event(defines.events.on_tick, function(event)
  ensure_storage()
  for player_index, refresh_tick in pairs(
    storage.agent_factorio_pending_environment_refresh
  ) do
    if event.tick >= refresh_tick then
      write_all_player_state(player_index)
      storage.agent_factorio_pending_environment_refresh[player_index] = nil
    end
  end
end)

script.on_event(defines.events.on_player_changed_position, write_player_position_event)

script.on_event({
  defines.events.on_player_created,
  defines.events.on_player_changed_surface,
  defines.events.on_player_controller_changed,
  defines.events.on_player_driving_changed_state,
  defines.events.on_player_respawned,
  defines.events.on_player_main_inventory_changed
}, write_player_environment_event)

script.on_event({
  defines.events.on_built_entity,
  defines.events.on_player_mined_entity,
  defines.events.on_robot_built_entity,
  defines.events.on_robot_mined_entity,
  defines.events.on_entity_died,
  defines.events.on_resource_depleted,
  defines.events.on_blueprint_settings_pasted,
  defines.events.on_entity_settings_pasted,
  defines.events.script_raised_built,
  defines.events.script_raised_revive,
  defines.events.script_raised_destroy
}, schedule_nearby_world_event)

script.on_event("agent-factorio-export-context", function(event)
  write_game_data()
  if write_all_player_state(event.player_index) then
    game.get_player(event.player_index).print(
      "Agent Factorio: context exported at tick " .. game.tick .. "."
    )
  end
end)

script.on_event({
  "agent-factorio-observe-build-control",
  "agent-factorio-observe-remove-wire-control"
}, schedule_player_input_refresh)

commands.add_command(
  "agent-export-context",
  "Refresh the read-only context state for the design agent.",
  function(command)
    if command.player_index ~= nil then
      write_all_player_state(command.player_index)
    end
  end
)

remote.add_interface("agent_factorio_bridge", {
  export_context = function(player_index)
    return write_all_player_state(player_index or 1)
  end
})
