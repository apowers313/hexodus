// A password that is easy to write down: four words, each one of about 1,400, so one of 3,600,000,000,000. The robot
// allows ten tries a minute.
export function suggest(): string {
  const numbers = crypto.getRandomValues(new Uint32Array(4)); // also there without https
  return [...numbers].map((n) => WORDS[n % WORDS.length]).join('-');
}

export const WORDS = `
  acorn acrobat adventure airport alarm album alley almond aluminum amazing amber anchor angle animal ankle answer
  antique antler anvil apple apricot apron aquarium arch archer arena armor arrow artichoke artist ash asparagus aspen
  asteroid astronaut athlete atlas atom attic autumn avenue avocado award awning azure backpack bacon badge badger
  bagel baker bakery balcony ballad ballet balloon bamboo banana band banjo banner barbecue barber bargain barley barn
  barometer barrel baseball basil basin basket basketball bay beach beacon bead beak beam bean bear beaver bed beech
  beehive beetle beetroot bell belt bench berry bicycle birch bird birthday biscuit bishop blackbird blackboard blanket
  blaze blender block blossom blouse blue blueberry board boat bobbin bolt bonnet book bookcase bookmark boomerang boot
  border bottle boulder boulevard bow bowl box bracelet bracket branch brass bread breakfast breeze brick bridge bright
  brisk broadcast broccoli bronze brook broom brother brown brush bubble bucket buckle budget buffalo buffet bugle
  builder bulb bulldozer bumblebee bundle bungalow bunny burger burrow bus bush butter buttercup butterfly button
  cabbage cabin cabinet cable cactus cafeteria cake calcium calculator calendar calf camel camera camp campfire canal
  canary candle candlestick candy canoe cantaloupe canvas canyon cape captain caramel caravan card cargo caribou
  carnation carnival carousel carpet carrot carton cartoon cashew casserole castle catalog caterpillar cattle
  cauliflower cave cedar celebrate celery cellar cello cement center cereal chain chair chalk champion chandelier
  chapel chapter charcoal chariot charm chart checkers cheddar cheese cheetah chemist cherry chess chestnut chicken
  chickpea chimney chin chipmunk chisel chocolate choir chowder cider cinema cinnamon circle circus citrus city clam
  clapper clarinet clay clever cliff cloak clock cloth cloud clover clubhouse coach coast coastline coat cobalt cobbler
  cockatoo cocoa coconut coffee coin colander collar color comb comet comfort compass compost concert concrete confetti
  cookbook cookie copper coral coriander cork corn corner cornfield cosmos cottage cotton couch cougar country
  courtyard cousin cove cover cowbell cradle cranberry crane crater crayon cream creek cricket crimson crisp crocodile
  croissant crossword crown crumb crystal cube cuckoo cucumber cup cupboard cupcake currant curtain cushion custard
  cycle cymbal cypress daffodil dairy daisy dance dancer dandelion dawn daylight decimal deer delta denim desert desk
  dessert diamond diary dictionary dinner dinosaur director dish dock dolphin dome donkey donut door doorbell doorway
  dove dragon dragonfly drawer dream dress drift driftwood drizzle drum duck duckling dumpling dune dusk dust eagle
  early earring earth earthworm easel east echo eclipse eggplant eggshell elbow elder electric elegant elephant
  elevator elk elm ember embroidery emerald emperor encore engine envelope equator eraser evening evergreen explorer
  fabric factory falcon family fancy farm farmer farmhouse feather fence fern ferry festival fiction fiddle field fig
  finch finger fir fire firefly fireplace firewood fish fisherman flag flame flamenco flamingo flannel flashlight flask
  flavor flint flour flower flute foam fog folder footpath footstep forest fork fossil fountain fox frame freckle
  freezer freight friend frog frost fruit furniture galaxy gallery gallon garage garden gardener garlic garnet gate
  gazebo gazelle gem gentle geyser giant giggle ginger gingerbread giraffe glacier glass globe glove glue goat gold
  goldfish gondola goose gooseberry gorilla graceful graduate grain grandma grandpa granite grape grapefruit graphite
  grass grasshopper gravel gravy green greenhouse grocer grove guitar guitarist gull gymnast hallway hammer hammock
  hamster handbag handle handshake harbor harmony harp harpoon harvest hat hatch hawk hay hazel hazelnut headlight
  hedge hedgehog helmet herald herb heron hexagon highland hill hillside hinge hippo hobby hockey holiday hollow holly
  homework honey honeycomb honeydew hood hoop hopscotch horizon horizontal horn horse hotel hour hourglass house
  houseboat humble hummus hurricane husky ice iceberg icicle igloo illustrate indigo inkwell insect inventor invitation
  iris island ivory ivy jacket jackpot jaguar jam jar jasmine jazz jelly jellyfish jersey jewel jigsaw jingle jockey
  journal journey jubilee judge juggler juice jumper jungle juniper jury kangaroo kayak kennel kernel ketchup kettle
  key keyboard kidney kilt kingdom kingfisher kitchen kitchenette kite kitten kiwi knee knight knob koala label lace
  ladder ladle ladybug lagoon lake lakeside lamb lamp landscape lantern larch lark laser latch lattice laundry lava
  lavender lawn leaf leather lemon lemonade lemur lentil leopard letter lettuce library light lighthouse lilac lily
  lime limestone linen lion lipstick lizard llama lobster locket log lollipop lotus lucky luggage lullaby lumber lunar
  lunch lynx lyric machine magazine magenta magnet magnolia magpie mailbox mammoth mandarin mandolin mango mantle maple
  marathon marble march margin marigold marina market marmalade maroon marsh marshmallow marten marvel mask mayor
  meadow measure medal medallion melody melon memory menu merchant mermaid meteor meter metro middle midnight milk
  milkshake mill mineral miniature mint minute mirror mitten model molasses mole moment monarch monkey month monument
  moon moonlight moose morning mosaic mosquito moss motor mountain mountaineer mouse muffin mug mulberry mural museum
  mushroom music musician mustard myth napkin narrow narwhal navy nectar needle nest nickel night nightingale nimble
  noble noodle noon north notebook notepad novel nugget number nut nutmeg oak oasis oat oatmeal observatory ocean
  octopus office olive omelet onion opal opera orange orbit orchard orchestra orchid oregano organ origami ostrich
  otter outfield oval oven overcoat owl oxygen oyster paddle page pail paint paintbrush painter pajamas palace palm
  pancake panda panel panther papaya paper paprika parachute parade paradise parakeet parcel park parrot parsley
  parsnip passenger pasta pasture path patio pavilion peach peacock peanut pear pearl pebble pecan pelican pencil
  pendulum penguin peninsula pepper peppermint percussion perfume persimmon pharmacy photo piano piccolo pickle picnic
  picture pie pigeon pillow pilot pine pineapple pink pinwheel pioneer pipe pirate pistachio pixel pizza planet plank
  plant plate platypus playground plaza plum plumber pocket poem poet polar polish pomegranate pond pony popcorn poplar
  poppy porcelain porch porcupine portable portrait postcard potato pottery powder prairie present pretzel prince
  printer prism projector promenade propeller pudding puddle pumpkin puppet puppy purple puzzle pyramid quail quarry
  quarter quartz queen quick quicksand quiet quill quilt quince quiver quotation rabbit raccoon radar radio radish raft
  railway rain rainbow raindrop raisin ramp ranch raspberry raven recipe record rectangle reef referee reindeer
  reservoir restaurant rhubarb rhyme rhythm ribbon rice ridge ring ripple river riverbank road robin rocket rocking
  rollerblade roof rooster rope rose rosemary round roundabout rowboat royal rubber ruby rug ruler rustic saddle
  saffron sail sailboat sailor salad salamander salmon salt sandal sandbox sandcastle sandwich sapphire satchel satin
  sauce saucepan sauna saxophone scallop scarecrow scarf scenery school science scientist scissors scooter score scout
  screen sculptor seagull seahorse seal seashell season seaweed secret seed seesaw sesame shadow shamrock shell shelter
  shepherd shield ship shipyard shoelace shore shortcake shoulder shovel shrimp shuttle sidewalk signal silhouette silk
  silver singer siren skate skateboard sketch ski skillet sky skylark skylight sled sleeve slipper slope smile smooth
  snail snow snowdrop snowflake snowman snowshoe soap soccer sock sofa solar soldier solstice sonnet soup south soybean
  spade spaghetti spark sparkle sparrow spatula spearmint spectrum sphere spice spider spinach spiral sponge spoon
  spring sprinkle sprout spruce square squash squirrel stable stadium stagecoach staircase stamp star starfish starling
  station statue steam steel stem stereo stew stone stool stopwatch stork storm story storybook stove straw strawberry
  stream street string stripe studio submarine subway sugar suitcase summer summit sun sundial sunflower sunlight
  sunrise sunset surf surfboard swallow swan sweater swift swing swordfish sycamore symbol symphony syrup table
  tablecloth tadpole tailor tambourine tangerine tango tape tapestry tartan taxi tea teacher teacup teapot teaspoon
  telescope temple tempo tennis tent terrace theater thermometer thimble thistle thread thrush thumb thunder
  thunderbolt thyme ticket tide tiger timber tiramisu toast toaster toboggan toffee tomato topaz torch tornado tortoise
  toucan towel tower town townhouse toy tractor trail train trampoline trapeze travel tray treasure tree treehouse
  triangle tricycle trombone trophy trout truck trumpet trunk tugboat tulip tundra tunnel turban turbine turkey turnip
  turquoise turtle tweed twig twilight twin typewriter ukulele umbrella uncle underground unicorn uniform universe
  upright upstairs utensil vacation valley vanilla vase vault vegetable velocity velvet veranda verse vertical vessel
  vibrant victory village vine vinegar vineyard viola violet violin visitor vivid volcano volleyball voyage waffle
  wagon waiter wallpaper walnut walrus waltz wardrobe warm water waterfall watermelon wave wavelength wax weasel
  weather weaver weekend west wetland whale wheat wheel wheelbarrow whirlpool whisker whisper whistle white wild
  wildflower willow wind windmill window windsock wing winter wintergreen wizard wolf wombat wonder wood woodland
  woodpecker wool workshop world wreath wren wrist wristwatch writer xylophone yacht yard yarn year yellow yesterday
  yodel yoga yogurt yolk young zebra zenith zephyr zeppelin zero zigzag zinc zipper zodiac zone zoo zucchini
`.trim().split(/\s+/); // prettier-ignore
