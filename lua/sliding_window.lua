local key_current  = KEYS[1]
local key_previous = KEYS[2]
local limit        = tonumber(ARGV[1])
local window_ms    = tonumber(ARGV[2])
local now_ms       = tonumber(ARGV[3])

local prev_count = tonumber(redis.call('GET', key_previous) or 0)
local curr_count = tonumber(redis.call('GET', key_current)  or 0)

local elapsed     = now_ms % window_ms
local prev_weight = (window_ms - elapsed) / window_ms
local weighted    = (prev_count * prev_weight) + curr_count

if weighted >= limit then
  return {0, weighted}
end

local new_count = redis.call('INCR', key_current)

if new_count == 1 then
  redis.call('PEXPIRE', key_current, window_ms * 2)
end

return {1, weighted + 1}