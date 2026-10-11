# Argos Architecture

# Interface 
- iOS App 
	- Navigation
	- Dashboard (for metrics)
	- Setting

# Edge Device
- Raspberry Pi
	- GPIO
		- GSP Module  : Location, Speed, etc
		- LoRA Module : Long Range Communication between Raspberry Pis
	- USB
		- UWB (Ultra Wide Band) : Disatance between Raspberry Pis


# Server (Master)
- Macbook Pro M3 
	- Load Balancer (Optional)
	- Database Management
	- JetStream Subscriber

# Server (Slave)
- Macbook Air M5

# Server (AI)
- Samsung Galaxybook Ultra 6
	- Storybook Maker with AI
