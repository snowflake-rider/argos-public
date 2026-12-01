-- Retain OSRM's bicycle access rules; do not infer rail or ferry travel in GPS gaps.
package.path = '/opt/?.lua;' .. package.path
local bicycle = require('bicycle')
local base_setup = bicycle.setup
local base_process_way = bicycle.process_way

bicycle.setup = function()
  local profile = base_setup()
  profile.use_public_transport = false
  profile.route_speeds = {}
  return profile
end

bicycle.process_way = function(profile, way, result, relations)
  local highway = way:get_value_by_key('highway')
  local railway = way:get_value_by_key('railway')
  if way:get_value_by_key('route') == 'ferry' or
      (railway and railway ~= '' and (not highway or highway == '')) then
    result.forward_mode = mode.inaccessible
    result.backward_mode = mode.inaccessible
    result.forward_speed = 0
    result.backward_speed = 0
    return
  end
  base_process_way(profile, way, result, relations)
  if result.forward_mode ~= mode.cycling and result.forward_mode ~= mode.pushing_bike then
    result.forward_mode = mode.inaccessible
    result.forward_speed = 0
  end
  if result.backward_mode ~= mode.cycling and result.backward_mode ~= mode.pushing_bike then
    result.backward_mode = mode.inaccessible
    result.backward_speed = 0
  end
end

return bicycle
